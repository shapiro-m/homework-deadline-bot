import os
import logging
import pickle
import json
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes, ConversationHandler
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
import random

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Константы для ConversationHandler
(SUBJECT, DESCRIPTION, DEADLINE, PRIORITY, 
 EDIT_CHOICE, EDIT_FIELD, EDIT_VALUE,
 NOTES, REMINDER_TIME) = range(9)

# Хранилище данных
homeworks = []
user_settings = {}
user_stats = {}
notes = {}

class Homework:
    def __init__(self, subject, description, due_date, chat_id, user_id, priority="normal"):
        self.id = len(homeworks) + 1
        self.subject = subject
        self.description = description
        self.due_date = due_date
        self.chat_id = chat_id
        self.user_id = user_id
        self.priority = priority
        self.created_at = datetime.now()
        self.completed = False
        self.completed_at = None
        self.notes = []
        self.reminder_sent = False
        self.tags = []

class UserSettings:
    def __init__(self, user_id):
        self.user_id = user_id
        self.timezone = "Europe/Moscow"
        self.reminder_24h = True
        self.reminder_1h = True
        self.reminder_custom = []
        self.notifications = True
        self.theme = "default"
        self.language = "ru"

# Сохранение и загрузка данных
def save_data():
    data = {
        'homeworks': homeworks,
        'user_settings': user_settings,
        'user_stats': user_stats,
        'notes': notes
    }
    try:
        with open('bot_data.pkl', 'wb') as f:
            pickle.dump(data, f)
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
        logger.info(f"Загружено: {len(homeworks)} заданий, {len(user_settings)} настроек")
    except FileNotFoundError:
        logger.info("Файл данных не найден, создаем новый")
    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")

# Определение приоритета
def get_priority_emoji(priority):
    return {
        'high': '🔴',
        'normal': '🟡',
        'low': '🟢'
    }.get(priority, '🟡')

def get_priority_text(priority):
    return {
        'high': 'Высокий',
        'normal': 'Обычный',
        'low': 'Низкий'
    }.get(priority, 'Обычный')

# Создание главного меню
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

# Создание клавиатуры для приоритета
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

# Создание клавиатуры настроек
def get_settings_keyboard(user_id):
    settings = user_settings.get(user_id, UserSettings(user_id))
    
    keyboard = [
        [
            InlineKeyboardButton(
                f"⏰ Напоминания: {'✅' if settings.notifications else '❌'}", 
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
            InlineKeyboardButton("🌍 Язык: Русский", callback_data="language"),
            InlineKeyboardButton("🎨 Тема", callback_data="theme")
        ],
        [
            InlineKeyboardButton("◀️ Назад", callback_data="back_to_main")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

# Обработка команды start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    # Инициализация настроек пользователя
    if user_id not in user_settings:
        user_settings[user_id] = UserSettings(user_id)
    
    # Инициализация статистики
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
    
    # Главное меню
    if data == "back_to_main":
        await query.edit_message_text(
            "📚 *Главное меню*\nВыбери действие:",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
    
    # Добавление задания
    elif data == "add_hw":
        context.user_data['adding_hw'] = True
        context.user_data['hw_step'] = SUBJECT
        await query.edit_message_text(
            "📝 *Новое задание*\n\n"
            "Шаг 1/4: Введи название предмета:",
            parse_mode='Markdown'
        )
    
    # Список заданий
    elif data == "list_hw":
        await show_homeworks_list(query, user_id)
    
    # Просмотр выполненным
    elif data == "completed_hw":
        await show_completed_homeworks(query, user_id)
    
    # Статистика
    elif data == "stats":
        await show_stats(query, user_id)
    
    # Достижения
    elif data == "achievements":
        await show_achievements(query, user_id)
    
    # Настройки
    elif data == "settings":
        await query.edit_message_text(
            "⚙️ *Настройки*\nВыбери параметр:",
            parse_mode='Markdown',
            reply_markup=get_settings_keyboard(user_id)
        )
    
    # Переключение уведомлений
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
    
    # Переключение напоминания за 24ч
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
    
    # Переключение напоминания за 1ч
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
    
    # Заметки
    elif data == "notes_menu":
        await show_notes_menu(query, user_id)
    
    # Поиск
    elif data == "search":
        context.user_data['searching'] = True
        await query.edit_message_text(
            "🔍 *Поиск заданий*\n\n"
            "Введи ключевое слово для поиска:",
            parse_mode='Markdown'
        )
    
    # Календарь
    elif data == "calendar":
        await show_calendar(query, user_id)
    
    # Обработка приоритетов
    elif data.startswith("priority_"):
        priority = data.split("_")[1]
        context.user_data['priority'] = priority
        context.user_data['hw_step'] = DEADLINE
        await query.edit_message_text(
            f"📅 *Шаг 3/4*\n\n"
            f"Приоритет: {get_priority_emoji(priority)} {get_priority_text(priority)}\n\n"
            f"Введи дату дедлайна (ДД.ММ.ГГГГ):",
            parse_mode='Markdown'
        )
    
    # Обработка удаления
    elif data.startswith("delete_"):
        hw_id = int(data.split("_")[1])
        hw = find_homework_by_id(hw_id)
        if hw:
            homeworks.remove(hw)
            save_data()
            await query.edit_message_text(
                f"✅ *Задание удалено:*\n"
                f"📚 {hw.subject}: {hw.description}",
                parse_mode='Markdown',
                reply_markup=get_main_menu()
            )
    
    # Обработка выполнения
    elif data.startswith("complete_"):
        hw_id = int(data.split("_")[1])
        hw = find_homework_by_id(hw_id)
        if hw:
            hw.completed = True
            hw.completed_at = datetime.now()
            
            # Обновление статистики
            stats = user_stats.get(user_id, {})
            stats['total_completed'] = stats.get('total_completed', 0) + 1
            stats['points'] = stats.get('points', 0) + 10
            
            # Обновление стрика
            today = datetime.now().date()
            if stats.get('last_completed_date') != today:
                stats['streak'] = stats.get('streak', 0) + 1
                stats['last_completed_date'] = today
            
            # Проверка уровня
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
            "📭 *Нет активных заданий!*\n\n"
            "Создай новое задание!",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return
    
    # Сортировка по дате
    user_homeworks.sort(key=lambda x: x.due_date)
    
    text = "📚 *Активные задания:*\n\n"
    keyboard = []
    
    for hw in user_homeworks:
        days_left = (hw.due_date - datetime.now()).days
        
        # Индикатор срочности
        if days_left < 0:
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

# Показать статистику
async def show_stats(query, user_id):
    stats = user_stats.get(user_id, {
        'total_created': 0,
        'total_completed': 0,
        'streak': 0,
        'points': 0,
        'level': 1
    })
    
    total = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id])
    completed = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id and hw.completed])
    active = total - completed
    overdue = len([hw for hw in homeworks if hw.chat_id == query.message.chat_id and not hw.completed and hw.due_date < datetime.now()])
    
    completion_rate = (completed / total * 100) if total > 0 else 0
    
    text = f"""
📊 *Статистика*

*Общая:*
📝 Всего заданий: {total}
✅ Выполнено: {completed}
📚 Активных: {active}
⚠️ Просрочено: {overdue}
📈 Процент выполнения: {completion_rate:.1f}%

*Достижения:*
⭐ Очки: {stats.get('points', 0)}
🏆 Уровень: {stats.get('level', 1)}
🔥 Серия: {stats.get('streak', 0)} дней

*Прогресс уровня:*
{'█' * (stats.get('points', 0) % 100 // 10)}{'░' * (10 - stats.get('points', 0) % 100 // 10)}
{stats.get('points', 0) % 100}/100 до следующего уровня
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
        ("🌱 Новичок", "Создай первое задание", completed >= 0),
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
    
    # Группировка по датам
    from collections import defaultdict
    by_date = defaultdict(list)
    for hw in user_homeworks:
        by_date[hw.due_date.date()].append(hw)
    
    # Сортировка дат
    dates = sorted(by_date.keys())
    
    if not dates:
        await query.edit_message_text(
            "📅 *Календарь пуст*",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return
    
    text = "📅 *Календарь дедлайнов*\n\n"
    
    # Ближайшие 7 дней
    today = datetime.now().date()
    for i in range(7):
        date = today + timedelta(days=i)
        if date in by_date:
            text += f"*{date.strftime('%d.%m.%Y')}* ({['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][date.weekday()]}):\n"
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
        await query.edit_message_text(
            "📝 *Заметки*\n\n"
            "У тебя пока нет заметок.\n"
            "Напиши заметку в следующем сообщении:",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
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
    
    # Обработка добавления задания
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
                due_date = datetime.strptime(text, "%d.%m.%Y")
                hw = Homework(
                    subject=context.user_data['hw_subject'],
                    description=context.user_data['hw_description'],
                    due_date=due_date,
                    chat_id=update.effective_chat.id,
                    user_id=user_id,
                    priority=context.user_data.get('priority', 'normal')
                )
                homeworks.append(hw)
                
                # Обновление статистики
                stats = user_stats.get(user_id, {})
                stats['total_created'] = stats.get('total_created', 0) + 1
                user_stats[user_id] = stats
                
                save_data()
                
                # Очистка данных
                del context.user_data['adding_hw']
                del context.user_data['hw_step']
                del context.user_data['hw_subject']
                del context.user_data['hw_description']
                if 'priority' in context.user_data:
                    del context.user_data['priority']
                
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
    
    # Обработка поиска
    elif 'searching' in context.user_data:
        search_results = [hw for hw in homeworks if hw.chat_id == update.effective_chat.id and text.lower() in hw.subject.lower() or text.lower() in hw.description.lower()]
        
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
    
    # Обработка заметок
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
        
        # Проверка настроек пользователя
        settings = user_settings.get(hw.user_id, UserSettings(hw.user_id))
        
        if not settings.notifications:
            continue
        
        # Напоминание за 24 часа
        if settings.reminder_24h and timedelta(hours=23) <= time_left < timedelta(hours=24):
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Выполнено", callback_data=f"complete_{hw.id}")]
            ])
            
            await app.bot.send_message(
                chat_id=hw.chat_id,
                text=f"⚠️ *Завтра дедлайн!*\n\n"
                     f"{get_priority_emoji(hw.priority)} *{hw.subject}*\n"
                     f"📝 {hw.description}\n"
                     f"📅 {hw.due_date.strftime('%d.%m.%Y')}",
                parse_mode='Markdown',
                reply_markup=keyboard
            )
            hw.reminder_sent = True
        
        # Напоминание за 1 час
        elif settings.reminder_1h and timedelta(0) <= time_left < timedelta(hours=1) and not hw.reminder_sent:
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Выполнено", callback_data=f"complete_{hw.id}")]
            ])
            
            await app.bot.send_message(
                chat_id=hw.chat_id,
                text=f"🔔 *СРОЧНО! Дедлайн через {int(time_left.seconds/60)} минут!*\n\n"
                     f"{get_priority_emoji(hw.priority)} *{hw.subject}*\n"
                     f"📝 {hw.description}",
                parse_mode='Markdown',
                reply_markup=keyboard
            )
            hw.reminder_sent = True

# Функция поиска задания
def find_homework_by_id(hw_id):
    for hw in homeworks:
        if hw.id == hw_id:
            return hw
    return None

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
    app.add_handler(CommandHandler("stats", lambda u, c: show_stats(u.callback_query, u.effective_user.id) if u.callback_query else None))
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
    
    # Ежедневная очистка в 3:00
    scheduler.add_job(
        save_data,
        trigger=CronTrigger(hour=3, minute=0),
        id='daily_save',
        name='Daily data save',
        replace_existing=True
    )
    
    scheduler.start()
    
    logger.info("Бот запущен!")
    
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

if __name__ == '__main__':
    import asyncio
    asyncio.run(main())
if __name__ == '__main__':
    main()
    from flask import Flask
import threading

app = Flask(__name__)

@app.route('/')
@app.route('/health')
def health():
    return "OK", 200

def run_web():
    app.run(host='0.0.0.0', port=10000)

# Запускаем веб-сервер в отдельном потоке
if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    # Дальше идёт ваш обычный код бота (bot.polling() и т.д.)
