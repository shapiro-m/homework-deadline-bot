import os
import logging
import pickle
import asyncio
from datetime import datetime, timedelta
from collections import defaultdict
from uuid import uuid4
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from aiohttp import web

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Константы для шагов добавления задания
(SUBJECT, DESCRIPTION, DEADLINE, PRIORITY) = range(4)

# Хранилище данных
homeworks = []
user_settings = {}
user_stats = {}
notes = {}

class Homework:
    def __init__(self, subject, description, due_date, chat_id, user_id, priority="normal"):
        self.id = uuid4().hex
        self.subject = subject
        self.description = description
        self.due_date = due_date
        self.chat_id = chat_id
        self.user_id = user_id
        self.priority = priority
        self.created_at = datetime.now()
        self.completed = False
        self.completed_at = None
        self.reminder_24h_sent = False
        self.reminder_1h_sent = False

class UserSettings:
    def __init__(self, user_id):
        self.user_id = user_id
        self.reminder_24h = True
        self.reminder_1h = True
        self.notifications = True

# Сохранение и загрузка данных
def save_data():
    data = {
        'homeworks': homeworks,
        'user_settings': user_settings,
        'user_stats': user_stats,
        'notes': notes
    }
    try:
        with open('bot_data.pkl.tmp', 'wb') as f:
            pickle.dump(data, f)
        os.replace('bot_data.pkl.tmp', 'bot_data.pkl')
        logger.info("Данные сохранены")
    except Exception as e:
        logger.error(f"Ошибка сохранения: {e}")

def load_data():
    global homeworks, user_settings, user_stats, notes
    try:
        with open('bot_data.pkl', 'rb') as f:
            data = pickle.load(f)
            homeworks = data.get('homeworks', [])
            user_settings = data.get('user_settings', {})
            user_stats = data.get('user_stats', {})
            notes = data.get('notes', {})
        migrated = False
        for hw in homeworks:
            if isinstance(hw.id, int):
                hw.id = uuid4().hex
                hw.due_date = hw.due_date.replace(hour=23, minute=59)
                hw.reminder_24h_sent = hw.reminder_sent
                hw.reminder_1h_sent = False
                del hw.reminder_sent
                migrated = True
        if migrated:
            save_data()
        logger.info(f"Загружено: {len(homeworks)} заданий")
    except FileNotFoundError:
        logger.info("Файл данных не найден, создаем новый")
    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")

# Вспомогательные функции
def get_priority_emoji(priority):
    return {'high': '🔴', 'normal': '🟡', 'low': '🟢'}.get(priority, '🟡')

def get_priority_text(priority):
    return {'high': 'Высокий', 'normal': 'Обычный', 'low': 'Низкий'}.get(priority, 'Обычный')

def find_homework_by_id(hw_id, user_id, chat_id):
    for hw in homeworks:
        if hw.id == hw_id and hw.user_id == user_id and hw.chat_id == chat_id:
            return hw
    return None

# Создание клавиатур
def get_main_menu():
    keyboard = [
        [
            InlineKeyboardButton("📝 Новое задание", callback_data="add_hw"),
            InlineKeyboardButton("📋 Мои задания", callback_data="list_hw")
        ],
        [
            InlineKeyboardButton("📊 Статистика", callback_data="stats"),
            InlineKeyboardButton("🏆 Достижения", callback_data="achievements")
        ],
        [
            InlineKeyboardButton("📝 Заметки", callback_data="notes_menu"),
            InlineKeyboardButton("⚙️ Настройки", callback_data="settings")
        ],
        [
            InlineKeyboardButton("🔍 Поиск", callback_data="search"),
            InlineKeyboardButton("📅 Календарь", callback_data="calendar")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_priority_keyboard():
    keyboard = [
        [
            InlineKeyboardButton("🔴 Высокий", callback_data="priority_high"),
            InlineKeyboardButton("🟡 Обычный", callback_data="priority_normal")
        ],
        [
            InlineKeyboardButton("🟢 Низкий", callback_data="priority_low")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_settings_keyboard(user_id):
    settings = user_settings.get(user_id, UserSettings(user_id))
    keyboard = [
        [
            InlineKeyboardButton(
                f"⏰ Уведомления: {'✅' if settings.notifications else '❌'}", 
                callback_data="toggle_notifications"
            )
        ],
        [
            InlineKeyboardButton(
                f"🔔 За 24ч: {'✅' if settings.reminder_24h else '❌'}", 
                callback_data="toggle_24h"
            )
        ],
        [
            InlineKeyboardButton(
                f"⏱ За 1ч: {'✅' if settings.reminder_1h else '❌'}", 
                callback_data="toggle_1h"
            )
        ],
        [
            InlineKeyboardButton("◀️ Назад", callback_data="back_to_main")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

# Health check для UptimeRobot
async def health_check(request):
    return web.Response(text="OK", status=200)

# Обработка команды start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    if user_id not in user_settings:
        user_settings[user_id] = UserSettings(user_id)
    
    if user_id not in user_stats:
        user_stats[user_id] = {
            'total_created': 0,
            'total_completed': 0,
            'streak': 0,
            'last_completed_date': None,
            'points': 0,
            'level': 1
        }
    
    welcome_text = f"""
🎓 *Привет, {update.effective_user.first_name}!*

Я твой персональный помощник для управления домашними заданиями!

🚀 *Мои возможности:*
• 📝 Управление заданиями
• ⏰ Умные напоминания
• 📊 Статистика и достижения
• 🏆 Система уровней
• 📝 Заметки
• 🔍 Поиск
• 📅 Календарь дедлайнов

Выбери действие из меню ниже!
    """
    
    await update.message.reply_text(
        welcome_text,
        parse_mode='Markdown',
        reply_markup=get_main_menu()
    )

# Обработчик callback-запросов
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = query.from_user.id
    
    if data == "back_to_main":
        await query.edit_message_text(
            "📚 *Главное меню*\nВыбери действие:",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
    
    elif data == "add_hw":
        context.user_data['adding_hw'] = True
        context.user_data['hw_step'] = SUBJECT
        await query.edit_message_text(
            "📝 *Новое задание*\n\nШаг 1/4: Введи название предмета:",
            parse_mode='Markdown'
        )
    
    elif data == "list_hw":
        await show_homeworks_list(query, user_id)
    
    elif data == "completed_hw":
        await show_completed_homeworks(query, user_id)
    
    elif data == "stats":
        await show_stats(query, user_id)
    
    elif data == "achievements":
        await show_achievements(query, user_id)
    
    elif data == "settings":
        await query.edit_message_text(
            "⚙️ *Настройки*\nВыбери параметр:",
            parse_mode='Markdown',
            reply_markup=get_settings_keyboard(user_id)
        )
    
    elif data == "toggle_notifications":
        settings = user_settings.get(user_id, UserSettings(user_id))
        settings.notifications = not settings.notifications
        user_settings[user_id] = settings
        save_data()
        await query.edit_message_text(
            "⚙️ *Настройки*\nВыбери параметр:",
            parse_mode='Markdown',
            reply_markup=get_settings_keyboard(user_id)
        )
    
    elif data == "toggle_24h":
        settings = user_settings.get(user_id, UserSettings(user_id))
        settings.reminder_24h = not settings.reminder_24h
        user_settings[user_id] = settings
        save_data()
        await query.edit_message_text(
            "⚙️ *Настройки*\nВыбери параметр:",
            parse_mode='Markdown',
            reply_markup=get_settings_keyboard(user_id)
        )
    
    elif data == "toggle_1h":
        settings = user_settings.get(user_id, UserSettings(user_id))
        settings.reminder_1h = not settings.reminder_1h
        user_settings[user_id] = settings
        save_data()
        await query.edit_message_text(
            "⚙️ *Настройки*\nВыбери параметр:",
            parse_mode='Markdown',
            reply_markup=get_settings_keyboard(user_id)
        )
    
    elif data == "notes_menu":
        await show_notes_menu(query, user_id)
    
    elif data == "search":
        context.user_data['searching'] = True
        await query.edit_message_text(
            "🔍 *Поиск заданий*\n\nВведи ключевое слово для поиска:",
            parse_mode='Markdown'
        )
    
    elif data == "calendar":
        await show_calendar(query, user_id)
    
    elif data.startswith("priority_"):
        priority = data.split("_")[1]
        context.user_data['priority'] = priority
        context.user_data['hw_step'] = DEADLINE
        await query.edit_message_text(
            f"📅 *Шаг 4/4*\n\nПриоритет: {get_priority_emoji(priority)} {get_priority_text(priority)}\n\n"
            f"Введи дату дедлайна (ДД.ММ.ГГГГ):",
            parse_mode='Markdown'
        )
    
    elif data.startswith("delete_"):
        hw_id = data.split("_", 1)[1]
        hw = find_homework_by_id(hw_id, user_id, query.message.chat_id)
        if hw:
            homeworks.remove(hw)
            save_data()
            await query.edit_message_text(
                f"✅ *Задание удалено:*\n📚 {hw.subject}: {hw.description}",
                parse_mode='Markdown',
                reply_markup=get_main_menu()
            )
    
    elif data.startswith("complete_"):
        hw_id = data.split("_", 1)[1]
        hw = find_homework_by_id(hw_id, user_id, query.message.chat_id)
        if hw and not hw.completed:
            hw.completed = True
            hw.completed_at = datetime.now()
            
            stats = user_stats.get(user_id, {})
            stats['total_completed'] = stats.get('total_completed', 0) + 1
            stats['points'] = stats.get('points', 0) + 10
            
            today = datetime.now().date()
            if stats.get('last_completed_date') != today:
                stats['streak'] = stats.get('streak', 0) + 1
                stats['last_completed_date'] = today
            
            points = stats['points']
            stats['level'] = points // 100 + 1
            
            user_stats[user_id] = stats
            save_data()
            
            await query.edit_message_text(
                f"🎉 *Отлично! Задание выполнено!*\n\n"
                f"📚 {hw.subject}: {hw.description}\n"
                f"⭐ +10 очков\n"
                f"🔥 Серия: {stats['streak']} дней\n"
                f"📊 Уровень: {stats['level']}",
                parse_mode='Markdown',
                reply_markup=get_main_menu()
            )

# Показать список заданий
async def show_homeworks_list(query, user_id):
    user_homeworks = [hw for hw in homeworks if hw.chat_id == query.message.chat_id and not hw.completed]
    
    if not user_homeworks:
        await query.edit_message_text(
            "📭 *Нет активных заданий!*\n\nСоздай новое задание!",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return
    
    user_homeworks.sort(key=lambda x: x.due_date)
    
    text = "📚 *Активные задания:*\n\n"
    keyboard = []
    
    for hw in user_homeworks:
        now = datetime.now()
        days_left = (hw.due_date.date() - now.date()).days

        if hw.due_date < now:
            urgency = "🔴 ПРОСРОЧЕНО!"
        elif days_left == 0:
            urgency = "🟠 Сегодня!"
        elif days_left <= 2:
            urgency = f"🟡 {days_left} дн."
        else:
            urgency = f"🟢 {days_left} дн."
        
        priority_emoji = get_priority_emoji(hw.priority)
        
        text += f"{priority_emoji} *{hw.subject}*\n"
        text += f"📝 {hw.description}\n"
        text += f"📅 {hw.due_date.strftime('%d.%m.%Y')} | {urgency}\n\n"
        
        keyboard.append([
            InlineKeyboardButton(f"✅ {hw.subject}", callback_data=f"complete_{hw.id}"),
            InlineKeyboardButton(f"🗑", callback_data=f"delete_{hw.id}")
        ])
    
    keyboard.append([InlineKeyboardButton("◀️ Назад", callback_data="back_to_main")])
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

# Показать выполненные задания
async def show_completed_homeworks(query, user_id):
    completed = [hw for hw in homeworks if hw.chat_id == query.message.chat_id and hw.completed]
    
    if not completed:
        await query.edit_message_text(
            "📭 *Нет выполненных заданий!*",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return
    
    text = "✅ *Выполненные задания:*\n\n"
    for hw in completed:
        text += f"✓ {hw.subject}: {hw.description}\n"
        text += f"📅 {hw.due_date.strftime('%d.%m.%Y')}\n\n"
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=get_main_menu()
    )

# Показать статистику
async def show_stats(query, user_id):
    stats = user_stats.get(user_id, {})
    
    total = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id])
    completed = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id and hw.completed])
    active = total - completed
    overdue = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id and not hw.completed and hw.due_date < datetime.now()])
    
    completion_rate = (completed / total * 100) if total > 0 else 0
    points = stats.get('points', 0)
    level = stats.get('level', 1)
    streak = stats.get('streak', 0)
    
    text = f"""
📊 *Статистика*

*Общая:*
📝 Всего заданий: {total}
✅ Выполнено: {completed}
📚 Активных: {active}
⚠️ Просрочено: {overdue}
📈 Процент выполнения: {completion_rate:.1f}%

*Достижения:*
⭐ Очки: {points}
🏆 Уровень: {level}
🔥 Серия: {streak} дней

*Прогресс уровня:*
{'█' * (points % 100 // 10)}{'░' * (10 - points % 100 // 10)}
{points % 100}/100 до следующего уровня
    """
    
    keyboard = [
        [InlineKeyboardButton("🏆 Достижения", callback_data="achievements")],
        [InlineKeyboardButton("◀️ Назад", callback_data="back_to_main")]
    ]
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

# Показать достижения
async def show_achievements(query, user_id):
    stats = user_stats.get(user_id, {})
    completed = stats.get('total_completed', 0)
    
    achievements = [
        ("🌱 Новичок", "Создай первое задание", True),
        ("📝 Ученик", "Выполни 5 заданий", completed >= 5),
        ("🎯 Целеустремленный", "Выполни 10 заданий", completed >= 10),
        ("💪 Трудяга", "Выполни 25 заданий", completed >= 25),
        ("🏆 Мастер", "Выполни 50 заданий", completed >= 50),
        ("🔥 Серия 3", "3 дня подряд", stats.get('streak', 0) >= 3),
        ("🔥🔥 Серия 7", "7 дней подряд", stats.get('streak', 0) >= 7),
        ("🌟 Легенда", "100+ очков", stats.get('points', 0) >= 100),
    ]
    
    text = "🏆 *Достижения*\n\n"
    for name, desc, unlocked in achievements:
        emoji = "✅" if unlocked else "🔒"
        text += f"{emoji} *{name}*: {desc}\n"
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=get_main_menu()
    )

# Показать календарь
async def show_calendar(query, user_id):
    user_homeworks = [hw for hw in homeworks if hw.chat_id == query.message.chat_id and not hw.completed]
    
    by_date = defaultdict(list)
    for hw in user_homeworks:
        by_date[hw.due_date.date()].append(hw)
    
    dates = sorted(by_date.keys())
    
    if not dates:
        await query.edit_message_text(
            "📅 *Календарь пуст*",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return
    
    text = "📅 *Календарь дедлайнов*\n\n"
    
    today = datetime.now().date()
    days_of_week = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']
    
    for i in range(7):
        date = today + timedelta(days=i)
        if date in by_date:
            text += f"*{date.strftime('%d.%m.%Y')}* ({days_of_week[date.weekday()]}):\n"
            for hw in by_date[date]:
                text += f"  {get_priority_emoji(hw.priority)} {hw.subject}\n"
            text += "\n"
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=get_main_menu()
    )

# Показать меню заметок
async def show_notes_menu(query, user_id):
    user_notes = notes.get(user_id, [])
    
    if not user_notes:
        context.user_data['adding_note'] = True
        await query.edit_message_text(
            "📝 *Заметки*\n\nУ тебя пока нет заметок.\nНапиши заметку в следующем сообщении:",
            parse_mode='Markdown'
        )
        return
    
    text = "📝 *Твои заметки:*\n\n"
    for i, note in enumerate(user_notes, 1):
        text += f"{i}. {note}\n"
    
    await query.edit_message_text(
        text,
        parse_mode='Markdown',
        reply_markup=get_main_menu()
    )

# Обработка текстовых сообщений
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text
    
    if 'adding_hw' in context.user_data:
        step = context.user_data.get('hw_step', SUBJECT)
        
        if step == SUBJECT:
            context.user_data['hw_subject'] = text
            context.user_data['hw_step'] = DESCRIPTION
            await update.message.reply_text("📝 Шаг 2/4: Введи описание задания:")
        
        elif step == DESCRIPTION:
            context.user_data['hw_description'] = text
            context.user_data['hw_step'] = PRIORITY
            await update.message.reply_text(
                "🎯 Шаг 3/4: Выбери приоритет задания:",
                reply_markup=get_priority_keyboard()
            )
        
        elif step == DEADLINE:
            try:
                due_date = datetime.strptime(text, "%d.%m.%Y").replace(hour=23, minute=59)
                hw = Homework(
                    subject=context.user_data['hw_subject'],
                    description=context.user_data['hw_description'],
                    due_date=due_date,
                    chat_id=update.effective_chat.id,
                    user_id=user_id,
                    priority=context.user_data.get('priority', 'normal')
                )
                homeworks.append(hw)
                
                stats = user_stats.get(user_id, {})
                stats['total_created'] = stats.get('total_created', 0) + 1
                user_stats[user_id] = stats
                
                save_data()
                
                for key in ['adding_hw', 'hw_step', 'hw_subject', 'hw_description', 'priority']:
                    if key in context.user_data:
                        del context.user_data[key]
                
                await update.message.reply_text(
                    f"✅ *Задание добавлено!*\n\n"
                    f"📚 Предмет: {hw.subject}\n"
                    f"📝 Описание: {hw.description}\n"
                    f"📅 Дедлайн: {hw.due_date.strftime('%d.%m.%Y')}\n"
                    f"🎯 Приоритет: {get_priority_emoji(hw.priority)} {get_priority_text(hw.priority)}",
                    parse_mode='Markdown',
                    reply_markup=get_main_menu()
                )
            except ValueError:
                await update.message.reply_text("❌ Неверный формат даты! Попробуй еще раз (ДД.ММ.ГГГГ):")
    
    elif 'searching' in context.user_data:
        search_results = [hw for hw in homeworks if hw.chat_id == update.effective_chat.id and 
                         (text.lower() in hw.subject.lower() or text.lower() in hw.description.lower())]
        
        if search_results:
            result_text = f"🔍 *Результаты поиска для '{text}':*\n\n"
            for hw in search_results:
                result_text += f"• *{hw.subject}*: {hw.description}\n"
                result_text += f"  📅 {hw.due_date.strftime('%d.%m.%Y')}\n\n"
        else:
            result_text = f"🔍 *Ничего не найдено для '{text}'*"
        
        del context.user_data['searching']
        
        await update.message.reply_text(
            result_text,
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
    
    elif 'adding_note' in context.user_data:
        user_notes = notes.get(user_id, [])
        user_notes.append(text)
        notes[user_id] = user_notes
        save_data()
        
        del context.user_data['adding_note']
        
        await update.message.reply_text(
            "✅ *Заметка добавлена!*",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
    
    else:
        await update.message.reply_text(
            "Используй кнопки меню для управления ботом!",
            reply_markup=get_main_menu()
        )

# Функция проверки дедлайнов
async def check_deadlines(app):
    now = datetime.now()
    for hw in homeworks:
        if hw.completed:
            continue
        
        time_left = hw.due_date - now
        
        settings = user_settings.get(hw.user_id, UserSettings(hw.user_id))
        
        if not settings.notifications:
            continue
        
        if (settings.reminder_24h and not hw.reminder_24h_sent
                and timedelta(hours=1) <= time_left <= timedelta(hours=24)):
            notice = "⚠️ До дедлайна меньше суток!"
            reminder_flag = "reminder_24h_sent"
        elif (settings.reminder_1h and not hw.reminder_1h_sent
                and timedelta(0) <= time_left < timedelta(hours=1)):
            minutes = int(time_left.total_seconds() / 60)
            notice = f"🔔 СРОЧНО! Дедлайн через {minutes} минут!"
            reminder_flag = "reminder_1h_sent"
        else:
            continue

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Выполнено", callback_data=f"complete_{hw.id}")]
        ])
        try:
            await app.bot.send_message(
                chat_id=hw.chat_id,
                text=f"{notice}\n\n{get_priority_emoji(hw.priority)} {hw.subject}\n"
                     f"📝 {hw.description}\n📅 {hw.due_date:%d.%m.%Y}",
                reply_markup=keyboard
            )
        except TelegramError:
            logger.exception("Не удалось отправить напоминание о задании %s", hw.id)
            continue

        setattr(hw, reminder_flag, True)
        save_data()


# Сохраняем в том же цикле событий, что и обработчики.
async def save_data_periodically():
    save_data()


# Основная функция
async def main():
    # Загрузка данных
    load_data()
    
    # Получение токена
    token = os.getenv('TELEGRAM_TOKEN')
    if not token:
        raise ValueError("TELEGRAM_TOKEN не найден")
    
    # Создание приложения
    app = Application.builder().token(token).build()
    
    # Добавление обработчиков
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Настройка планировщика
    scheduler = AsyncIOScheduler()
    
    # Проверка дедлайнов каждые 15 минут
    scheduler.add_job(
        check_deadlines,
        trigger=IntervalTrigger(minutes=15),
        args=[app],
        id='check_deadlines',
        name='Check deadlines every 15 minutes',
        replace_existing=True
    )
    
    # Ежедневное сохранение в 3:00
    scheduler.add_job(
        save_data_periodically,
        trigger=CronTrigger(hour=3, minute=0),
        id='daily_save',
        name='Daily data save',
        replace_existing=True
    )
    
    scheduler.start()
    
    # Создаем веб-сервер для health check
    web_app = web.Application()
    web_app.router.add_get('/health', health_check)
    web_app.router.add_get('/', health_check)
    
    runner = web.AppRunner(web_app)
    await runner.setup()
    
    port = int(os.getenv('PORT', 8000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    
    logger.info(f"Бот запущен! Health check на порту {port}")
    
    # Запускаем бота
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    
    # Держим бота запущенным
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
