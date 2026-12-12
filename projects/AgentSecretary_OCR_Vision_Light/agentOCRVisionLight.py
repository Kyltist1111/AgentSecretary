# Импортируем библиотеки
import os, time, logging, pytesseract, base64, fitz, docx
from pathlib import Path
from typing import Optional
from PIL import Image
import ollama
from pydantic import BaseModel, Field
from enum import Enum
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

# ================= НАСТРОЙКИ =================
BASE_DIR = Path(__file__).parent.resolve()

# Создаем путь к папке "Папки для работы"
WORK_DIR = BASE_DIR / "Папки для работы"

# "Входящие" лежит внутри "Папки для работы"
INBOX_DIR = WORK_DIR / "Входящие"

# Создаем папку "Папки для работы", если её нет
WORK_DIR.mkdir(exist_ok=True)
(WORK_DIR / "Логи").mkdir(parents=True, exist_ok=True)

# Путь к Tesseract проекта
pytesseract.pytesseract.tesseract_cmd = str((BASE_DIR.parent.parent / "tools" / "Tesseract-OCR" / "tesseract.exe").resolve())

# Лог называется agentOCRVision.log
logging.basicConfig(filename=WORK_DIR / "Логи" / "agentOCRVisionLight.log", level=logging.INFO, format="%(asctime)s - %(message)s", encoding='utf-8')

# ENUM (СТРОГИЕ КАТЕГОРИИ)
class Category(str, Enum):
    INVOICE = "Счет"
    CONTRACT = "Договор"
    ARCHIVE = "Архив"
    MEME = "Мем"
    UNKNOWN = "Неизвестно"

class TargetFolder(str, Enum):
    INVOICES = "Счета"
    CONTRACTS = "Договоры"
    ARCHIVE = "Архив"
    MEMES = "Мемы"
    REVIEW = "Требует_внимания"

# СХЕМА ДАННЫХ
class FileAction(BaseModel):
    category: Category = Field(description="Категория документа. Выбери ТОЛЬКО из: Счет, Договор, Архив, Мем, Неизвестно")
    target_folder: TargetFolder = Field(description="Папка назначения. Выбери ТОЛЬКО из: Счета, Договоры, Архив, Мемы, Требует_внимания")
    new_filename: str = Field(description="Новое имя файла с расширением. Пример: 'Счет_ООО_Ромашка_2024-10-25.pdf'")
    deadline: Optional[str] = Field(default=None, description="Дата дедлайна в формате ГГГГ-ММ-ДД")
    reason: str = Field(default="Причина не указана", description="Краткое объяснение решения (1-2 предложения)")

# ================= ФУНКЦИЯ ЧТЕНИЯ ФАЙЛА =================
def extract_text(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    try:
        if ext in ['.txt', '.md']: 
            return file_path.read_text(encoding='utf-8')
        elif ext == '.docx': 
            return "\n".join([p.text for p in docx.Document(file_path).paragraphs])
        elif ext == '.pdf':
            doc = fitz.open(file_path)
            text = "\n".join([page.get_text() for page in doc])
            doc.close()
            return text if len(text.strip()) > 50 else "PDF пуст или это скан"
        elif ext in ['.png', '.jpg', '.jpeg']:
            # Для картинок используем Tesseract OCR
            return pytesseract.image_to_string(Image.open(file_path), lang='rus+eng')
        return "Неподдерживаемый формат"
    except Exception as e:
        return f"Ошибка чтения: {e}"

# ================= ФУНКЦИЯ АНАЛИЗА (ТЕКСТОВАЯ МОДЕЛЬ) =================
def analyze_text(file_path: Path, text: str) -> FileAction:
    """Отправляет текст в текстовую модель qwen2.5:3b"""
    prompt = """Ты агент-секретарь. Проанализируй документ и верни JSON.
    
ПРАВИЛА:
1. category: Выбери ТОЛЬКО из [Счет, Договор, Архив, Мем, Неизвестно]
2. target_folder: Выбери ТОЛЬКО из [Счета, Договоры, Архив, Мемы, Требует_внимания]
3. new_filename: ОБЯЗАТЕЛЬНО включи расширение файла (.txt, .pdf, .jpg и т.д.)!
4. reason: ОБЯЗАТЕЛЬНО напиши краткое объяснение (минимум 5 слов)!
5. Если это счет — извлеки дату оплаты в deadline (формат ГГГГ-ММ-ДД)
6. Если не уверен — category=Неизвестно, target_folder=Требует_внимания
7. ЗАПРЕЩЕНО выдумывать свои категории или папки!

ПРАВИЛА СОРТИРОВКИ:
1. СЧЕТА: Если есть суммы, реквизиты, фразы "Оплатить до", "Счет №". -> Папка "Счета"
2. ДОГОВОРЫ: Если есть условия, фразы "Договор", "Акт", "Стороны обязуются". -> Папка "Договоры"
3. МЕМЫ: Если это юмор, шутки, мемы, смешные картинки, анекдоты, забавные заметки, саркастические тексты. -> Папка "Мемы"
4. АРХИВ: Если это справочная информация (ГОСТы, СНиПы, инструкции, регламенты, прайс-листы), презентации, реклама. -> Папка "Архив"
5. ТРЕБУЕТ_ВНИМАНИЯ: Только если текст вообще нечитаем, файл поврежден или ты абсолютно не понимаешь суть. -> Папка "Требует_внимания" """
    
    try:
        resp = ollama.chat(
            model='qwen2.5:3b',  # ОБЛЕГЧЁННАЯ текстовая модель (для 4-6 ГБ RAM)
            messages=[
                {'role': 'system', 'content': prompt},
                {'role': 'user', 'content': f"Файл: {file_path.name}\nТекст:\n{text[:3000]}"}
            ],
            format=FileAction.model_json_schema(),
            options={'temperature': 0.5}
        )
        return FileAction.model_validate_json(resp['message']['content'])
    except Exception as e:
        logging.error(f"Ошибка текстовой модели для {file_path.name}: {e}")
        return FileAction(
            category=Category.UNKNOWN,
            target_folder=TargetFolder.REVIEW,
            new_filename=file_path.name,
            reason=f"Сбой текстовой модели: {str(e)}"
        )

# ================= ФУНКЦИЯ АНАЛИЗА (VISION МОДЕЛЬ) =================
def analyze_vision(file_path: Path) -> FileAction:
    """Отправляет картинку напрямую в зрячую модель qwen2.5vl:3b"""
    prompt = """Ты агент-секретарь с компьютерным зрением. Проанализируй изображение и верни JSON.
    
ПРАВИЛА:
1. category: Выбери ТОЛЬКО из [Счет, Договор, Архив, Мем, Неизвестно]
2. target_folder: Выбери ТОЛЬКО из [Счета, Договоры, Архив, Мемы, Требует_внимания]
3. new_filename: ОБЯЗАТЕЛЬНО включи расширение файла (.txt, .pdf, .jpg и т.д.)!
4. reason: ОБЯЗАТЕЛЬНО напиши краткое объяснение (минимум 5 слов)!
5. Если это счет — извлеки дату оплаты в deadline (формат ГГГГ-ММ-ДД)
6. Если не уверен — category=Неизвестно, target_folder=Требует_внимания
7. ЗАПРЕЩЕНО выдумывать свои категории или папки!

ПРАВИЛА СОРТИРОВКИ:
1. СЧЕТА: Если видишь суммы, реквизиты, фразы "Оплатить до", "Счет №". -> Папка "Счета"
2. ДОГОВОРЫ: Если видишь условия, фразы "Договор", "Акт", "Стороны обязуются". -> Папка "Договоры"
3. МЕМЫ: Если это юмор, шутки, мемы, смешные картинки, анекдоты, забавные изображения, саркастические тексты на картинке. -> Папка "Мемы"
4. АРХИВ: Если это справочная информация (ГОСТы, СНиПы, инструкции), реклама. -> Папка "Архив"
5. ТРЕБУЕТ_ВНИМАНИЯ: Только если изображение нечитаемо или ты абсолютно не понимаешь суть. -> Папка "Требует_внимания" """
    
    try:
        # Кодируем картинку в base64
        with open(file_path, "rb") as img:
            b64 = base64.b64encode(img.read()).decode('utf-8')
        
        resp = ollama.chat(
            model='qwen2.5vl:3b',  # ОБЛЕГЧЁННАЯ зрячая модель (для 4-6 ГБ RAM)
            messages=[
                {'role': 'system', 'content': prompt},
                {
                    'role': 'user',
                    'content': f"Файл: {file_path.name}. Проанализируй это изображение.",
                    'images': [b64]
                }
            ],
            format=FileAction.model_json_schema(),
            options={'temperature': 0.5}
        )
        return FileAction.model_validate_json(resp['message']['content'])
    except Exception as e:
        logging.error(f"Ошибка Vision модели для {file_path.name}: {e}")
        return FileAction(
            category=Category.UNKNOWN,
            target_folder=TargetFolder.REVIEW,
            new_filename=file_path.name,
            reason=f"Сбой Vision модели: {str(e)}"
        )

# ================= ГЛАВНАЯ ФУНКЦИЯ АНАЛИЗА =================
def analyze(file_path: Path, text: str) -> FileAction:
    """
    Логика:
    1. Сначала отправляем текст в текстовую модель
    2. Если результат = "Требует_внимания" И файл — картинка → отправляем в Vision модель
    3. Если Vision уверена (не "Требует_внимания") → используем её решение
    """
    ext = file_path.suffix.lower()
    
    # Шаг 1: Текстовая модель
    print("    Шаг 1: Текстовая модель (qwen2.5:3b)...")
    action = analyze_text(file_path, text)
    
    # Шаг 2: Если "Требует_внимания" и это картинка → Vision модель
    if action.target_folder == TargetFolder.REVIEW and ext in ['.png', '.jpg', '.jpeg']:
        print("    Шаг 2: Vision модель (qwen2.5vl:3b)")
        vision_action = analyze_vision(file_path)
        
        # Если Vision уверена (не "Требует_внимания") → используем её решение
        if vision_action.target_folder != TargetFolder.REVIEW:
            print(f"  ✅ Vision модель исправила решение: {vision_action.category.value} -> {vision_action.target_folder.value}")
            return vision_action
        else:
            print("  ❌ Vision модель тоже не уверена — оставляем в Требует_внимания")
    
    return action

# ================= ФУНКЦИЯ ИСПОЛНЕНИЯ =================
def execute(file_path: Path, action: FileAction):
    target = WORK_DIR / action.target_folder.value
    target.mkdir(parents=True, exist_ok=True)
    
    # ЖЁСТКАЯ ЗАЩИТА РАСШИРЕНИЯ:
    original_ext = file_path.suffix  # Оригинальное расширение, например: .jpg
    original_ext_lower = original_ext.lower()
    
    # Берём ТОЛЬКО имя файла (без путей), на случай если ИИ вернул полный путь
    new_name = Path(action.new_filename).name
    
    # ШАГ 1: Убираем ОДНО расширение (последнее)
    if '.' in new_name:
        new_name = new_name.rsplit('.', 1)[0]
    
    # ШАГ 2: Убираем ВСЕ повторения оригинального расширения
    # Это защитит от случаев типа ".jpg.jpg.jpg"
    while new_name.lower().endswith(original_ext_lower):
        new_name = new_name[:-len(original_ext)]
    
    # Если имя получилось пустым (ИИ вернул только расширение) — используем оригинальное имя
    if not new_name.strip():
        new_name = file_path.stem
        logging.warning(f"ИИ вернул пустое имя для {file_path.name}, использовано оригинальное")
    
    # Формируем финальное имя: имя от ИИ + ОРИГИНАЛЬНОЕ расширение
    final_name = f"{new_name}{original_ext}"
    
    # Логируем, если ИИ пытался изменить расширение
    ai_ext = Path(action.new_filename).suffix
    if ai_ext and ai_ext.lower() != original_ext_lower:
        logging.warning(f"ИИ попытался изменить расширение: {ai_ext} → {original_ext} (использовано оригинальное)")
    
    # Проверяем на дубликаты
    final = target / final_name
    counter = 1
    while final.exists():
        final = target / f"{new_name}_{counter}{original_ext}"
        counter += 1
    
    try:
        file_path.rename(final)
        msg = f"Файл {file_path.name} обработан: помещен в {action.target_folder.value}, причина: {action.reason}"
        logging.info(msg)
        print(f"✅ {msg}")
    except Exception as e:
        logging.error(f"Ошибка перемещения: {e}")


# ================= СЛУШАТЕЛЬ ПАПКИ =================
class Handler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory: return
        fp = Path(event.src_path)
        if fp.name.startswith('~$') or fp.suffix.lower() == '.tmp': return
        print(f"\nНовый файл: {fp.name}")
        time.sleep(2)
        print("Читаю...")
        text = extract_text(fp)
        print("Анализирую (OCR → Vision)...")
        action = analyze(fp, text)
        print(f"Решение: {action.category.value} -> {action.target_folder.value}")
        execute(fp, action)

# ================= ТОЧКА ВХОДА =================
if __name__ == "__main__":
    print(f"🚀 Агент OCR+Vision (Light) запущен. Папка: {INBOX_DIR}")
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    
    obs = Observer()
    obs.schedule(Handler(), str(INBOX_DIR), recursive=False)
    obs.start()
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt:
        obs.stop()
    obs.join()

    