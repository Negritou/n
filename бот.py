import os
import random
import logging
import sqlite3
import re
import requests
import pickle  # Для сериализации модели
from PIL import Image, ImageDraw, ImageFont
import io
from collections import defaultdict, Counter
from datetime import datetime, timedelta
import asyncio
import time
import telebot
from telebot import async_telebot, types
from telebot.async_telebot import AsyncTeleBot

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Конфигурация
BOT_TOKEN = '8264999237:AAF8vYU8W77B2WEXTYKlql33OlJpNZUrRwQ'

# Настройки бота
CHAIN_LENGTH = 9
MAX_MESSAGE_LENGTH = 1000
ACTIVITY_PROBABILITY = 0.05
RANDOM_MESSAGE_PROBABILITY = 1
LEARNING_ENABLED = True
REPLY_PROBABILITY = 0.3
REACTION_PROBABILITY = 1
STICKER_PROBABILITY = 1
POLL_PROBABILITY = 0.5
MEMORY_RECALL_PROBABILITY = 0.02
TRIGGER_WORDS = ["тян", "тянка", "нейротян", "говори"]


def overlay_text_on_image(image_bytes, text, font_path=None, font_size=32):
    """
    Накладывает текст на изображение с полупрозрачным фоном.
    Возвращает байты нового изображения.
    """
    try:
        # Открываем изображение
        image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        width, height = image.size
        # Создаём слой для текста
        txt_layer = Image.new("RGBA", image.size, (255, 255, 255, 0))
        draw = ImageDraw.Draw(txt_layer)
        # Шрифт
        try:
            if font_path and os.path.exists(font_path):
                font = ImageFont.truetype(font_path, font_size)
            else:
                font = ImageFont.load_default()
        except Exception as font_error:
            logger.warning(f"Не удалось загрузить шрифт: {font_error}")
            font = ImageFont.load_default()
        # Размер текста
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        # Позиция — центр снизу
        x = max(10, (width - text_width) // 2)
        y = max(10, height - text_height - 30)
        # Полупрозрачный фон под текст
        padding = 12
        rect_x1 = x - padding
        rect_y1 = y - padding
        rect_x2 = x + text_width + padding
        rect_y2 = y + text_height + padding
        draw.rectangle([rect_x1, rect_y1, rect_x2, rect_y2], fill=(0, 0, 0, 180))
        # Белый текст
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 255))
        # Объединяем слои
        combined = Image.alpha_composite(image, txt_layer)
        # Конвертируем в RGB для сохранения в JPEG
        if combined.mode in ("RGBA", "LA"):
            background = Image.new("RGB", combined.size, (255, 255, 255))
            if combined.mode == "RGBA":
                background.paste(combined, mask=combined.split()[-1])
            else:
                background.paste(combined)
            combined = background
        # Сохраняем в байты
        output = io.BytesIO()
        combined.save(output, format="JPEG", quality=95)
        output.seek(0)
        return output.getvalue()
    except Exception as e:
        logger.error(f"Ошибка наложения текста на изображение: {e}")
        return None


class MarkovChain:
    def __init__(self, chain_length=3):
        self.chain_length = chain_length
        self.model = defaultdict(lambda: defaultdict(int))
        self.starts = defaultdict(int)
        self.words_count = 0
        self.usernames = set()
        self.word_freq = Counter()

    def clean_text(self, text):
        """Очистка текста — оставляем только осмысленные символы"""
        if not text:
            return ""
        text = re.sub(r'^/\w+(@\w+)?', '', text)
        text = re.sub(
            r'[^\w\sа-яА-ЯёЁa-zA-Z.,!?;:()\-@#%^&*_+=<>|/\\~`"\'\[\]{}✅❌⭐🌟🔥❤️😂🤣😊😍😘🥰😎🤩🙄🤔🤐🙂🙃😉😌😔😋😜🤪💪👍👎🙏👌👋👏🙌🤝💅🐶🐱🐭🐹🐰🦊🐻🐼🐨🐯🦁🐮🐷🐸🐒🙈🙉🙊🐔🐧🐦🐤🦆🦅🦉🦇🐺🐗🐴🦄🐝🐛🦋🐌🐞🐜🦟🦗🕷🐢🐍🦎🦂🦀🦑🐙🐚🦠💐🌸🌺🌹🥀🌻🌼🌾🌲🌳🌴🌵🌷🎉🎊🎈✨🌟💫🔥🌈☀️🌙⭐💥💢💤🎵🎶🎤🎧🎼🎹🥁🪗🎷🎺🎸🪕🎻🎲🎯🎳🎮🕹🎰💰💳💵💴💶💷💸💹💎🔗📌📍📎📏📐✂️🗃🗄🗑🔒🔓🔑🔨🪓⛏️⚒️🛠️🗡️💣🏹🛡️🪖⚕️🌡️🩹🩺💊💉🩸🧪🧬🔭🔬🕯️💡🔋🔌⚙️🧰🧲🔧🔨🚪🛏️🛋️🚽🚿🛁🧴🧷🧹🧺🧻🛒🚬⚰️⚱️🗿🪙🪢🪡🧵🩲👖👕🧥👗👘👙🥿👠👡👢🎒👑💍💄🧵🪡]',
            ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text.lower()

    def learn_from_text(self, text, username=None):
        if not text:
            return
        if username:
            self.usernames.add(username.lower())
        text = self.clean_text(text)
        words = text.split()
        if len(words) < 1:
            return

        for w in words:
            self.word_freq[w] += 1

        if len(words) >= self.chain_length + 1:
            self.words_count += len(words)
            start_tuple = tuple(words[:self.chain_length])
            self.starts[start_tuple] += 1
            for i in range(len(words) - self.chain_length):
                state = tuple(words[i:i + self.chain_length])
                next_word = words[i + self.chain_length]
                self.model[state][next_word] += 1
        else:
            start_tuple = tuple(words + [''] * (self.chain_length - len(words)))[:self.chain_length]
            self.starts[start_tuple] += 1

    def _inject_username(self, sentence_words):
        if not self.usernames or random.random() > 0.25:
            return sentence_words
        username = random.choice(list(self.usernames))
        if len(sentence_words) > 1:
            pos = random.randint(0, len(sentence_words) - 1)
            if random.random() > 0.5:
                sentence_words.insert(pos, f"@{username}")
            else:
                sentence_words.insert(pos, username)
        return sentence_words

    def _choose_next_word(self, state, context_words=None):
        if state not in self.model:
            return None
        candidates = list(self.model[state].items())
        if context_words:
            boosted = []
            normal = []
            for word, count in candidates:
                if word in context_words:
                    boosted.append((word, count * 10))
                else:
                    normal.append((word, count))
            candidates = boosted + normal
        if not candidates:
            return None
        words, weights = zip(*candidates)
        return random.choices(words, weights=weights)[0]

    def generate_sentence(self, max_length=30, context_text=None):
        if not self.model and not self.starts:
            return "Я ещё не научилась говорить. Напишите что-нибудь!"
        try:
            context_words = set()
            if context_text:
                cleaned = self.clean_text(context_text)
                context_words = set(cleaned.split())

            if context_words and random.random() < 0.6:
                possible_starts = []
                for state in self.starts.keys():
                    if any(word in context_words for word in state if word):
                        possible_starts.append(state)
                if possible_starts:
                    current_state = random.choice(possible_starts)
                else:
                    current_state = random.choices(list(self.starts.keys()), weights=list(self.starts.values()))[0]
            else:
                current_state = random.choices(list(self.starts.keys()), weights=list(self.starts.values()))[0]

            sentence = list(current_state)
            for _ in range(max_length - len(sentence)):
                next_word = self._choose_next_word(tuple(sentence[-self.chain_length:]), context_words)
                if not next_word:
                    all_words = list(self.word_freq.keys())
                    if all_words:
                        next_word = random.choice(all_words)
                    else:
                        break
                sentence.append(next_word)
                if len(sentence) > 5 and random.random() < 0.1:
                    break

            sentence = self._inject_username(sentence)
            result = ' '.join([w for w in sentence if w])

            if random.random() < 0.4:
                parts = result.split()
                for _ in range(random.randint(0, 2)):
                    if len(parts) > 2:
                        idx = random.randint(1, len(parts) - 2)
                        parts[idx] = parts[idx] + ','
                result = ' '.join(parts)

            result = result.capitalize()
            if not result.endswith(('.', '!', '?', '…')):
                r = random.random()
                if r < 0.5:
                    result += random.choice(['.', '!', '?', '…'])
                elif r < 0.9:
                    emoji_list = [
                        '😊', '😂', '🤣', '😍', '🥰', '😎', '🤩', '🙄', '🤔', '🙂', '😉', '😌',
                        '❤️', '🔥', '🌟', '✨', '🎉', '🎊', '🌈', '☀️', '🌙', '⭐', '💥', '👍',
                        '👌', '👋', '👏', '🙌', '💪', '🙏', '💅', '🐶', '🐱', '🦊', '🐼', '🦄'
                    ]
                    result += ' ' + random.choice(emoji_list)
                else:
                    result += '!'
            return result
        except Exception as e:
            logger.error(f"Ошибка генерации: {e}")
            return "Что-то пошло не так..."

    # >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>
    # МЕТОДЫ ДЛЯ СОХРАНЕНИЯ И ЗАГРУЗКИ МОДЕЛИ
    # >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>
    def save_to_file(self, filepath="data/markov_model.pkl"):
        """Сохраняет всю модель в файл с помощью pickle."""
        try:
            # Преобразуем defaultdict в обычные dict для сериализации
            serializable_model = {}
            for state, next_words in self.model.items():
                serializable_model[state] = dict(next_words)

            data = {
                'chain_length': self.chain_length,
                'model': serializable_model,
                'starts': dict(self.starts),
                'words_count': self.words_count,
                'usernames': list(self.usernames),
                'word_freq': dict(self.word_freq)
            }
            with open(filepath, 'wb') as f:
                pickle.dump(data, f)
            logger.info(f"Модель успешно сохранена в {filepath}")
        except Exception as e:
            logger.error(f"Ошибка при сохранении модели: {e}")

    def load_from_file(self, filepath="data/markov_model.pkl"):
        """Загружает модель из файла."""
        if not os.path.exists(filepath):
            logger.info("Файл модели не найден, начинаем обучение с нуля.")
            return False
        try:
            with open(filepath, 'rb') as f:
                data = pickle.load(f)

            # Восстанавливаем структуры
            self.chain_length = data['chain_length']
            # Восстанавливаем model как defaultdict
            self.model = defaultdict(lambda: defaultdict(int))
            for state, next_words in data['model'].items():
                self.model[state] = defaultdict(int, next_words)

            self.starts = defaultdict(int, data['starts'])
            self.words_count = data['words_count']
            self.usernames = set(data['usernames'])
            self.word_freq = Counter(data['word_freq'])

            logger.info(f"Модель успешно загружена из {filepath}. Обучено на {self.words_count} словах.")
            return True
        except Exception as e:
            logger.error(f"Ошибка при загрузке модели: {e}")
            return False
    # <<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<


class Database:
    def __init__(self, db_path="chat_bot.db"):
        self.db_path = db_path

    def init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    user_id INTEGER,
                    username TEXT,
                    message_text TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    user_id INTEGER,
                    username TEXT,
                    message_text TEXT,
                    original_message_id INTEGER,
                    remembered_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    recalled INTEGER DEFAULT 0
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS stickers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    sticker_file_id TEXT,
                    usage_count INTEGER DEFAULT 1,
                    last_used DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    photo_file_id TEXT,
                    saved_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS videos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    video_file_id TEXT,
                    saved_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS audio (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    audio_file_id TEXT,
                    file_type TEXT CHECK(file_type IN ('audio', 'voice', 'music')),
                    saved_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS remember_cooldown (
                    user_id INTEGER,
                    chat_id INTEGER,
                    last_used DATETIME DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, chat_id)
                )
            ''')
            # Создаем индексы для ускорения запросов
            conn.execute('CREATE INDEX IF NOT EXISTS idx_sticker_chat ON stickers(chat_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_memory_chat ON memories(chat_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_photo_chat ON photos(chat_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_video_chat ON videos(chat_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_audio_chat ON audio(chat_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_message_timestamp ON messages(timestamp)')
            conn.commit()

    def save_message(self, chat_id, user_id, username, message_text):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    'INSERT INTO messages (chat_id, user_id, username, message_text) VALUES (?, ?, ?, ?)',
                    (chat_id, user_id, username, message_text)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error saving message: {e}")

    def get_all_messages(self):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    'SELECT message_text FROM messages ORDER BY timestamp DESC'
                )
                rows = cursor.fetchall()
                return [row[0] for row in rows if row[0]]
        except Exception as e:
            logger.error(f"Error getting all messages: {e}")
            return []

    def get_recent_messages(self, limit=10000):
        """Получает N последних сообщений для первоначального обучения."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    'SELECT message_text FROM messages ORDER BY timestamp DESC LIMIT ?',
                    (limit,)
                )
                rows = cursor.fetchall()
                return [row[0] for row in rows if row[0]]
        except Exception as e:
            logger.error(f"Error getting recent messages: {e}")
            return []

    def cleanup_old_messages(self, max_messages=50000):
        """Удаляет самые старые сообщения, если их количество превышает max_messages."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute('SELECT COUNT(*) FROM messages')
                count = cursor.fetchone()[0]
                if count > max_messages:
                    delete_count = count - max_messages
                    conn.execute(
                        '''DELETE FROM messages WHERE id IN (
                            SELECT id FROM messages ORDER BY timestamp ASC LIMIT ?
                        )''',
                        (delete_count,)
                    )
                    conn.commit()
                    logger.info(f"Очищено {delete_count} старых сообщений. Осталось {max_messages}.")
        except Exception as e:
            logger.error(f"Error cleaning up old messages: {e}")

    def get_recent_usernames(self, chat_id, limit=50):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    'SELECT DISTINCT username FROM messages WHERE chat_id = ? AND username IS NOT NULL AND username != "" ORDER BY timestamp DESC LIMIT ?',
                    (chat_id, limit)
                )
                rows = cursor.fetchall()
                return [row[0] for row in rows if row[0]]
        except Exception as e:
            logger.error(f"Error getting usernames: {e}")
            return []

    def remember_message(self, chat_id, user_id, username, message_text, original_message_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    '''INSERT INTO memories
                    (chat_id, user_id, username, message_text, original_message_id)
                    VALUES (?, ?, ?, ?, ?)''',
                    (chat_id, user_id, username, message_text, original_message_id)
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"Error remembering message: {e}")
            return False

    def recall_random_memory(self, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT username, message_text, remembered_at, recalled
                    FROM memories
                    WHERE chat_id = ? AND recalled < 5
                    ORDER BY (5 - recalled) DESC, RANDOM() LIMIT 1''',
                    (chat_id,)
                )
                row = cursor.fetchone()
                if row:
                    conn.execute(
                        'UPDATE memories SET recalled = recalled + 1 WHERE chat_id = ? AND message_text = ?',
                        (chat_id, row[1])
                    )
                    conn.commit()
                    username, text, remembered_at, recalled = row
                    try:
                        dt = datetime.strptime(remembered_at, '%Y-%m-%d %H:%M:%S')
                        time_str = dt.strftime('%d.%m в %H:%M')
                    except Exception:
                        time_str = remembered_at
                    return f"🧠 Вспомнил от @{username} ({time_str}):\n> {text}"
                return None
        except Exception as e:
            logger.error(f"Error recalling memory: {e}")
            return None

    def save_sticker(self, chat_id, sticker_file_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    'SELECT id, usage_count FROM stickers WHERE chat_id = ? AND sticker_file_id = ?',
                    (chat_id, sticker_file_id)
                )
                row = cursor.fetchone()
                if row:
                    conn.execute(
                        'UPDATE stickers SET usage_count = usage_count + 1, last_used = CURRENT_TIMESTAMP WHERE id = ?',
                        (row[0],)
                    )
                else:
                    conn.execute(
                        'INSERT INTO stickers (chat_id, sticker_file_id) VALUES (?, ?)',
                        (chat_id, sticker_file_id)
                    )
                conn.commit()
        except Exception as e:
            logger.error(f"Error saving sticker: {e}")

    def get_random_sticker(self, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT sticker_file_id
                    FROM stickers
                    WHERE chat_id = ?
                    ORDER BY RANDOM() LIMIT 1''',
                    (chat_id,)
                )
                row = cursor.fetchone()
                return row[0] if row else None
        except Exception as e:
            logger.error(f"Error getting random sticker: {e}")
            return None

    def save_photo(self, chat_id, photo_file_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    'INSERT INTO photos (chat_id, photo_file_id) VALUES (?, ?)',
                    (chat_id, photo_file_id)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error saving photo: {e}")

    def get_random_photo(self, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT id, photo_file_id FROM photos WHERE chat_id = ? ORDER BY RANDOM() LIMIT 1''',
                    (chat_id,)
                )
                row = cursor.fetchone()
                if row:
                    photo_id, file_id = row
                    conn.execute('DELETE FROM photos WHERE id = ?', (photo_id,))
                    conn.commit()
                    logger.info(f"Photo ID {photo_id} selected and deleted from DB.")
                    return file_id
                return None
        except Exception as e:
            logger.error(f"Error getting or deleting random photo: {e}")
            return None

    def save_video(self, chat_id, video_file_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    'INSERT INTO videos (chat_id, video_file_id) VALUES (?, ?)',
                    (chat_id, video_file_id)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error saving video: {e}")

    def get_random_video(self, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT id, video_file_id FROM videos WHERE chat_id = ? ORDER BY RANDOM() LIMIT 1''',
                    (chat_id,)
                )
                row = cursor.fetchone()
                if row:
                    video_id, file_id = row
                    conn.execute('DELETE FROM videos WHERE id = ?', (video_id,))
                    conn.commit()
                    logger.info(f"Video ID {video_id} selected and deleted from DB.")
                    return file_id
                return None
        except Exception as e:
            logger.error(f"Error getting or deleting random video: {e}")
            return None

    def save_audio(self, chat_id, audio_file_id, file_type='audio'):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    'INSERT INTO audio (chat_id, audio_file_id, file_type) VALUES (?, ?, ?)',
                    (chat_id, audio_file_id, file_type)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error saving audio: {e}")

    def get_random_audio(self, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT id, audio_file_id, file_type FROM audio WHERE chat_id = ? ORDER BY RANDOM() LIMIT 1''',
                    (chat_id,)
                )
                row = cursor.fetchone()
                if row:
                    audio_id, file_id, file_type = row
                    conn.execute('DELETE FROM audio WHERE id = ?', (audio_id,))
                    conn.commit()
                    logger.info(f"Audio ID {audio_id} selected and deleted from DB.")
                    return file_id, file_type
                return None, None
        except Exception as e:
            logger.error(f"Error getting or deleting random audio: {e}")
            return None, None

    def can_remember(self, user_id, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    '''SELECT last_used FROM remember_cooldown
                    WHERE user_id = ? AND chat_id = ?''',
                    (user_id, chat_id)
                )
                row = cursor.fetchone()
                if not row:
                    return True
                last_used = datetime.strptime(row[0], '%Y-%m-%d %H:%M:%S')
                cooldown_duration = timedelta(minutes=30)
                if datetime.now() - last_used > cooldown_duration:
                    return True
                return False
        except Exception as e:
            logger.error(f"Error checking remember cooldown: {e}")
            return True

    def update_remember_cooldown(self, user_id, chat_id):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    '''INSERT OR REPLACE INTO remember_cooldown (user_id, chat_id, last_used)
                    VALUES (?, ?, CURRENT_TIMESTAMP)''',
                    (user_id, chat_id)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error updating remember cooldown: {e}")


class ChatBot:
    def __init__(self, token):
        self.bot = AsyncTeleBot(token)
        self.db = Database()
        self.markov_chain = MarkovChain(CHAIN_LENGTH)
        self.chat_activity = defaultdict(lambda: {'last_message': 0, 'message_count': 0})
        self.last_random_message = defaultdict(float)
        self.last_sticker_time = defaultdict(float)
        self.last_poll_time = defaultdict(float)
        self.last_reaction_time = defaultdict(float)
        self.last_memory_time = defaultdict(float)
        self.last_photo_time = defaultdict(float)
        self.last_global_photo_time = defaultdict(float)
        self.last_global_video_time = defaultdict(float)
        self.last_global_audio_time = defaultdict(float)
        self.trigger_words = [word.lower() for word in TRIGGER_WORDS]
        # Счетчик для периодического сохранения модели
        self.messages_since_last_save = 0
        self.SAVE_MODEL_EVERY = 1000  # Сохранять модель каждые 1000 сообщений

    def initialize(self):
        self.db.init_db()

        # Очищаем старые сообщения, чтобы база не разрасталась
        self.db.cleanup_old_messages(max_messages=50000)

        # Пытаемся загрузить существующую модель
        model_loaded = self.markov_chain.load_from_file("data/markov_model.pkl")

        if not model_loaded:
            # Если модель не найдена, обучаемся на последних 10000 сообщениях
            logger.info("Начинаем первоначальное обучение на последних сообщениях...")
            messages = self.db.get_recent_messages(limit=10000)
            for msg in messages:
                self.markov_chain.learn_from_text(msg)
            logger.info(f"Первоначальное обучение завершено на {len(messages)} сообщениях.")
            # Сохраняем новую модель
            self.markov_chain.save_to_file("data/markov_model.pkl")

        # Создаём папку для шрифтов и модели
        os.makedirs("data", exist_ok=True)

    async def start_bot(self):
        @self.bot.message_handler(content_types=['new_chat_members'])
        async def handle_new_members(message):
            try:
                bot_user = await self.bot.get_me()
                for member in message.new_chat_members:
                    if member.id == bot_user.id:
                        chat_id = message.chat.id
                        greet = ("Привет! Я умная тян-бот, которая учится на ваших сообщениях. "
                                 "Дайте мне префикс, и я начну общаться осмысленно 💬")
                        await self.bot.send_message(chat_id, greet)
                        break
            except Exception as e:
                logger.error(f"Error in new member handler: {e}")

        @self.bot.message_handler(content_types=['photo'])
        async def handle_photo(message):
            try:
                chat_id = message.chat.id
                if message.photo:
                    photo = message.photo[-1]
                    self.db.save_photo(chat_id, photo.file_id)
            except Exception as e:
                logger.error(f"Error handling photo: {e}")

        @self.bot.message_handler(content_types=['video'])
        async def handle_video(message):
            try:
                chat_id = message.chat.id
                if message.video:
                    self.db.save_video(chat_id, message.video.file_id)
            except Exception as e:
                logger.error(f"Error handling video: {e}")

        @self.bot.message_handler(content_types=['audio'])
        async def handle_audio(message):
            try:
                chat_id = message.chat.id
                if message.audio:
                    self.db.save_audio(chat_id, message.audio.file_id, 'audio')
            except Exception as e:
                logger.error(f"Error handling audio: {e}")

        @self.bot.message_handler(content_types=['voice'])
        async def handle_voice(message):
            try:
                chat_id = message.chat.id
                if message.voice:
                    self.db.save_audio(chat_id, message.voice.file_id, 'voice')
            except Exception as e:
                logger.error(f"Error handling voice: {e}")

        @self.bot.message_handler(content_types=['text'])
        async def handle_message(message):
            try:
                chat_id = message.chat.id
                user_id = message.from_user.id
                username = message.from_user.username
                message_text = message.text

                if message_text.startswith('/') and not message_text.startswith('/помни'):
                    return

                self.db.save_message(chat_id, user_id, username, message_text)
                if LEARNING_ENABLED:
                    self.markov_chain.learn_from_text(message_text, username)
                    # Инкрементальный счетчик для периодического сохранения модели
                    self.messages_since_last_save += 1
                    if self.messages_since_last_save >= self.SAVE_MODEL_EVERY:
                        self.markov_chain.save_to_file("data/markov_model.pkl")
                        self.messages_since_last_save = 0
                        logger.info("Модель периодически сохранена на диск.")

                self.chat_activity[chat_id]['last_message'] = time.time()
                self.chat_activity[chat_id]['message_count'] += 1

                await self.maybe_react(message)

                # Команда /помни
                if message_text.strip().lower() == '/помни':
                    if not self.db.can_remember(user_id, chat_id):
                        await self.bot.reply_to(message, "⏳ Подождите 30 минут перед повторным использованием.")
                        return
                    if message.reply_to_message and message.reply_to_message.text:
                        target_msg = message.reply_to_message
                        success = self.db.remember_message(
                            chat_id,
                            target_msg.from_user.id,
                            target_msg.from_user.username or f"user{target_msg.from_user.id}",
                            target_msg.text,
                            target_msg.message_id
                        )
                        if success:
                            self.db.update_remember_cooldown(user_id, chat_id)
                            await self.bot.reply_to(message, "🧠 Запомнено!")
                        else:
                            await self.bot.reply_to(message, "Ошибка при запоминании.")
                    else:
                        await self.bot.reply_to(message, "Ответьте реплаем на текстовое сообщение!")
                    return

                message_lower = message_text.lower()

                # 🖼️ Триггер: "тян скинь фото"
                if "тян скинь фото" in message_lower:
                    current_time = time.time()
                    if current_time - self.last_global_photo_time[chat_id] < 600:
                        remaining = int(600 - (current_time - self.last_global_photo_time[chat_id]))
                        await self.bot.reply_to(message, f"⏳ Подожди ещё {remaining} сек перед следующим фото!")
                        return

                    photo_file_id = self.db.get_random_photo(chat_id)
                    if photo_file_id:
                        try:
                            overlay_text = self.markov_chain.generate_sentence(max_length=random.randint(3, 10))
                            file_info = await self.bot.get_file(photo_file_id)
                            file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_info.file_path}"
                            response = requests.get(file_url)
                            if response.status_code != 200:
                                await self.bot.reply_to(message, "Не удалось загрузить фото 😢")
                                return
                            modified_image_bytes = overlay_text_on_image(
                                response.content,
                                overlay_text,
                                font_path="data/DejaVuSans.ttf"
                            )
                            if not modified_image_bytes:
                                await self.bot.reply_to(message, "Ошибка обработки фото 😥")
                                return
                            await self.bot.send_photo(chat_id, photo=modified_image_bytes,
                                                      reply_to_message_id=message.message_id)
                            self.last_global_photo_time[chat_id] = time.time()
                        except Exception as e:
                            logger.error(f"Error sending photo manually: {e}")
                            await self.bot.reply_to(message, "Не получилось отправить фото 🥺")
                    else:
                        await self.bot.reply_to(message, "У меня нет сохранённых фото 😢")
                    return

                # 🎥 Триггер: "тян скинь видео"
                if "тян скинь видео" in message_lower:
                    current_time = time.time()
                    if current_time - self.last_global_video_time[chat_id] < 600:
                        remaining = int(600 - (current_time - self.last_global_video_time[chat_id]))
                        await self.bot.reply_to(message, f"⏳ Подожди ещё {remaining} сек перед следующим видео!")
                        return

                    video_file_id = self.db.get_random_video(chat_id)
                    if video_file_id:
                        try:
                            await self.bot.send_video(chat_id, video_file_id, reply_to_message_id=message.message_id)
                            self.last_global_video_time[chat_id] = time.time()
                        except Exception as e:
                            logger.error(f"Error sending video manually: {e}")
                            await self.bot.reply_to(message, "Не получилось отправить видео 🥺")
                    else:
                        await self.bot.reply_to(message, "У меня нет сохранённых видео 😢")
                    return

                # 🔊 Триггер: "тян скинь аудио" (таймаут 120 секунд)
                if "тян скинь аудио" in message_lower:
                    current_time = time.time()
                    if current_time - self.last_global_audio_time[chat_id] < 120:
                        remaining = int(120 - (current_time - self.last_global_audio_time[chat_id]))
                        await self.bot.reply_to(message, f"⏳ Подожди ещё {remaining} сек перед следующим аудио!")
                        return

                    audio_file_id, file_type = self.db.get_random_audio(chat_id)
                    if audio_file_id:
                        try:
                            if file_type == 'voice':
                                await self.bot.send_voice(chat_id, audio_file_id,
                                                          reply_to_message_id=message.message_id)
                            else:
                                await self.bot.send_audio(chat_id, audio_file_id,
                                                          reply_to_message_id=message.message_id)
                            self.last_global_audio_time[chat_id] = time.time()
                        except Exception as e:
                            logger.error(f"Error sending audio manually: {e}")
                            await self.bot.reply_to(message, "Не получилось отправить аудио 🥺")
                    else:
                        await self.bot.reply_to(message, "У меня нет сохранённого аудио 😢")
                    return

                # 🎭 Триггер: "тян кинь стикер"
                if "тян кинь стикер" in message_lower:
                    sticker_file_id = self.db.get_random_sticker(chat_id)
                    if sticker_file_id:
                        try:
                            await self.bot.send_sticker(chat_id, sticker_file_id,
                                                        reply_to_message_id=message.message_id)
                            self.last_sticker_time[chat_id] = time.time()
                        except Exception as e:
                            logger.error(f"Error sending sticker manually: {e}")
                    else:
                        await self.bot.reply_to(message, "У меня пока нет стикеров 😢")
                    return

                # 📊 Триггер: "тян создай опрос"
                if "тян создай опрос" in message_lower:
                    option1 = self.markov_chain.generate_sentence(max_length=random.randint(5, 15))
                    option2 = self.markov_chain.generate_sentence(max_length=random.randint(5, 15))
                    question = self.markov_chain.generate_sentence(max_length=random.randint(3, 8)) + "?"
                    try:
                        await self.bot.send_poll(
                            chat_id=chat_id,
                            question=question,
                            options=[option1, option2],
                            is_anonymous=True,
                            type='regular',
                            reply_to_message_id=message.message_id
                        )
                        self.last_poll_time[chat_id] = time.time()
                    except Exception as e:
                        logger.error(f"Error sending poll manually: {e}")
                        await self.bot.reply_to(message, "Не получилось создать опрос 😥")
                    return

                # 🧠 Триггерные слова
                is_trigger = any(trigger in message_lower for trigger in self.trigger_words)
                if is_trigger or random.random() < ACTIVITY_PROBABILITY:
                    await asyncio.sleep(random.uniform(0.5, 2.5))
                    response = self.markov_chain.generate_sentence(
                        max_length=random.randint(6, 40),
                        context_text=message_text
                    )
                    if response:
                        if random.random() < 0.7:
                            await self.bot.reply_to(message, response)
                        else:
                            await self.bot.send_message(chat_id, response)
                        bot_user = await self.bot.get_me()
                        self.db.save_message(chat_id, bot_user.id, bot_user.username or "bot", response)
                    if is_trigger:
                        return

                # 🔄 Автоматические действия
                await self.send_random_messages(chat_id)
                await self.send_random_sticker(chat_id)
                await self.send_random_poll(chat_id)
                await self.recall_memory(chat_id)
                await self.send_random_photo(chat_id)
                await self.send_random_video(chat_id)
                await self.send_random_audio(chat_id)

            except Exception as e:
                logger.error(f"Error handling message: {e}")

        @self.bot.message_handler(content_types=['sticker'])
        async def handle_sticker(message):
            try:
                chat_id = message.chat.id
                sticker_file_id = message.sticker.file_id
                self.db.save_sticker(chat_id, sticker_file_id)
            except Exception as e:
                logger.error(f"Error handling sticker: {e}")

        @self.bot.message_handler(commands=['stats'])
        async def stats_command(message):
            chat_id = message.chat.id
            messages_count = len(self.db.get_all_messages())
            memories_count = self.get_memories_count(chat_id)
            words_count = self.markov_chain.words_count
            photos_count = self.get_photos_count(chat_id)
            videos_count = self.get_videos_count(chat_id)
            audio_count = self.get_audio_count(chat_id)
            stats_text = (
                f"📊 Статистика бота:\n"
                f"• Сообщений в чате: {messages_count}\n"
                f"• Запомненных фраз: {memories_count}\n"
                f"• Всего слов обучено: {words_count}\n"
                f"• Активность чата: {self.chat_activity[chat_id]['message_count']} сообщ.\n"
                f"• Известных пользователей: {len(self.markov_chain.usernames)}\n"
                f"• Сохранённых фото: {photos_count}\n"
                f"• Сохранённых видео: {videos_count}\n"
                f"• Сохранённого аудио: {audio_count}"
            )
            await self.bot.send_message(chat_id, stats_text)

        @self.bot.message_handler(commands=['generate'])
        async def generate_command(message):
            chat_id = message.chat.id
            response = self.markov_chain.generate_sentence(max_length=random.randint(10, 50))
            await self.bot.send_message(chat_id, response)

        asyncio.create_task(self.random_message_task())
        logger.info("🧠 Бот запущен и готов к осмысленному общению!")
        await self.bot.infinity_polling()

    def get_memories_count(self, chat_id):
        try:
            with sqlite3.connect(self.db.db_path) as conn:
                cursor = conn.execute('SELECT COUNT(*) FROM memories WHERE chat_id = ?', (chat_id,))
                return cursor.fetchone()[0]
        except:
            return 0

    def get_photos_count(self, chat_id):
        try:
            with sqlite3.connect(self.db.db_path) as conn:
                cursor = conn.execute('SELECT COUNT(*) FROM photos WHERE chat_id = ?', (chat_id,))
                return cursor.fetchone()[0]
        except:
            return 0

    def get_videos_count(self, chat_id):
        try:
            with sqlite3.connect(self.db.db_path) as conn:
                cursor = conn.execute('SELECT COUNT(*) FROM videos WHERE chat_id = ?', (chat_id,))
                return cursor.fetchone()[0]
        except:
            return 0

    def get_audio_count(self, chat_id):
        try:
            with sqlite3.connect(self.db.db_path) as conn:
                cursor = conn.execute('SELECT COUNT(*) FROM audio WHERE chat_id = ?', (chat_id,))
                return cursor.fetchone()[0]
        except:
            return 0

    async def maybe_react(self, message):
        chat_id = message.chat.id
        current_time = time.time()
        last_time = self.last_reaction_time.get(chat_id, 0)
        if (current_time - last_time > 60 and random.random() < REACTION_PROBABILITY and hasattr(message,
                                                                                                 'message_id')):
            reactions = ['❤️', '😂', '😮', '😢', '😡', '👍', '👎', '🤯', '🤔', '😱']
            reaction = random.choice(reactions)
            try:
                if hasattr(self.bot, 'set_message_reaction'):
                    await self.bot.set_message_reaction(
                        chat_id=chat_id,
                        message_id=message.message_id,
                        reaction=[types.ReactionTypeEmoji(reaction)]
                    )
                self.last_reaction_time[chat_id] = current_time
            except Exception as e:
                logger.warning(f"Не удалось поставить реакцию: {e}")

    async def send_random_sticker(self, chat_id):
        current_time = time.time()
        last_time = self.last_sticker_time.get(chat_id, 0)
        if (current_time - last_time > 1800 and random.random() < STICKER_PROBABILITY):
            sticker_file_id = self.db.get_random_sticker(chat_id)
            if sticker_file_id:
                try:
                    await self.bot.send_sticker(chat_id, sticker_file_id)
                    self.last_sticker_time[chat_id] = current_time
                except Exception as e:
                    logger.error(f"Error sending sticker: {e}")

    async def send_random_poll(self, chat_id):
        current_time = time.time()
        last_time = self.last_poll_time.get(chat_id, 0)
        if (current_time - last_time > 7200 and random.random() < POLL_PROBABILITY):
            option1 = self.markov_chain.generate_sentence(max_length=random.randint(5, 15))
            option2 = self.markov_chain.generate_sentence(max_length=random.randint(5, 15))
            question = self.markov_chain.generate_sentence(max_length=random.randint(3, 8)) + "?"
            try:
                await self.bot.send_poll(
                    chat_id=chat_id,
                    question=question,
                    options=[option1, option2],
                    is_anonymous=True,
                    type='regular'
                )
                self.last_poll_time[chat_id] = current_time
            except Exception as e:
                logger.error(f"Error sending poll: {e}")

    async def recall_memory(self, chat_id):
        current_time = time.time()
        last_time = self.last_memory_time.get(chat_id, 0)
        if current_time - last_time < 900:
            return
        if random.random() < MEMORY_RECALL_PROBABILITY:
            memory = self.db.recall_random_memory(chat_id)
            if memory:
                await asyncio.sleep(random.uniform(2, 8))
                await self.bot.send_message(chat_id, memory)
                self.last_memory_time[chat_id] = current_time

    async def send_random_photo(self, chat_id):
        current_time = time.time()
        last_time = self.last_photo_time.get(chat_id, 0)
        if (current_time - last_time > 3600 and random.random() < 0.1):
            photo_file_id = self.db.get_random_photo(chat_id)
            if photo_file_id:
                try:
                    overlay_text = self.markov_chain.generate_sentence(max_length=random.randint(3, 10))
                    file_info = await self.bot.get_file(photo_file_id)
                    file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_info.file_path}"
                    response = requests.get(file_url)
                    if response.status_code != 200:
                        logger.error("Не удалось скачать изображение для автоматической отправки")
                        return
                    modified_image_bytes = overlay_text_on_image(
                        response.content,
                        overlay_text,
                        font_path="data/DejaVuSans.ttf"
                    )
                    if not modified_image_bytes:
                        logger.error("Не удалось создать изображение с текстом для автоматической отправки")
                        return
                    await self.bot.send_photo(chat_id, photo=modified_image_bytes)
                    self.last_photo_time[chat_id] = current_time
                except Exception as e:
                    logger.error(f"Error processing and sending photo with overlay: {e}")

    async def send_random_video(self, chat_id):
        current_time = time.time()
        if random.random() < 0.05:
            video_file_id = self.db.get_random_video(chat_id)
            if video_file_id:
                try:
                    await self.bot.send_video(chat_id, video_file_id)
                except Exception as e:
                    logger.error(f"Error sending random video: {e}")

    async def send_random_audio(self, chat_id):
        current_time = time.time()
        if random.random() < 0.05:
            audio_file_id, file_type = self.db.get_random_audio(chat_id)
            if audio_file_id:
                try:
                    if file_type == 'voice':
                        await self.bot.send_voice(chat_id, audio_file_id)
                    else:
                        await self.bot.send_audio(chat_id, audio_file_id)
                except Exception as e:
                    logger.error(f"Error sending random audio: {e}")

    async def send_random_messages(self, chat_id):
        current_time = time.time()
        last_random = self.last_random_message.get(chat_id, 0)
        if (current_time - last_random > 3600 and random.random() < RANDOM_MESSAGE_PROBABILITY):
            recent_usernames = self.db.get_recent_usernames(chat_id)
            for username in recent_usernames:
                self.markov_chain.usernames.add(username.lower())
            response = self.markov_chain.generate_sentence(max_length=random.randint(5, 30))
            if response:
                try:
                    await self.bot.send_message(chat_id, response)
                    self.last_random_message[chat_id] = current_time
                    bot_user = await self.bot.get_me()
                    self.db.save_message(chat_id, bot_user.id, bot_user.username or "bot", response)
                except Exception as e:
                    logger.error(f"Error sending random message: {e}")

    async def random_message_task(self):
        while True:
            try:
                for chat_id in list(self.chat_activity.keys()):
                    if (time.time() - self.chat_activity[chat_id].get('last_message', 0)) < 7200:
                        await self.send_random_messages(chat_id)
                await asyncio.sleep(random.randint(300, 900))
            except Exception as e:
                logger.error(f"Error in random message task: {e}")
                await asyncio.sleep(60)


async def main():
    bot = ChatBot(BOT_TOKEN)
    bot.initialize()
    await bot.start_bot()


if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    asyncio.run(main())