# Импортируем библиотеки
import os, time, logging, base64, fitz, docx
from pathlib import Path
from typing import Optional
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

# Лог называется agentPydantic.log (как в первом коде)
logging.basicConfig(filename=WORK_DIR / "Логи" / "agentVisionPydantic.log", level=logging.INFO, format="%(asctime)s - %(message)s", encoding='utf-8')

# ================= ENUM (СТРОГИЕ КАТЕГОРИИ) =================
# Нейросеть ФИЗИЧЕСКИ не сможет выбрать ничего из этого списка
class Category(str, Enum):
    INVOICE = "Счет"
    CONTRACT = "Договор"
    ARCHIVE = "Архив/Мем"
    UNKNOWN = "Неизвестно"

class TargetFolder(str, Enum):
    INVOICES = "Счета"
    CONTRACTS = "Договоры"
    ARCHIVE = "Архив"
    REVIEW = "Требует_внимания"

# ================= СХЕМА ДАННЫХ =================
class FileAction(BaseModel):
    category: Category = Field(description="Категория документа. Выбери ТОЛЬКО из: Счет, Договор, Архив/Мем, Неизвестно")
    target_folder: TargetFolder = Field(description="Папка назначения. Выбери ТОЛЬКО из: Счета, Договоры, Архив, Требует_внимания")
    new_filename: str = Field(description="Новое имя файла с расширением. Пример: 'Счет_ООО_Ромашка_2024-10-25.pdf'")
    deadline: Optional[str] = Field(default=None, description="Дата дедлайна в формате ГГГГ-ММ-ДД")
    reason: str = Field(description="Краткое объяснение решения (1-2 предложения)")

# ================= ФУНКЦИЯ ЧТЕНИЯ ФАЙЛА =================
# Для текстовых файлов извлекаем текст, для картинок возвращаем пустую строку
# (картинку нейросеть увидит сама через base64)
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
            # Картинки не читаем текстом — нейросеть увидит их сама
            return ""
        return "Неподдерживаемый формат"
    except Exception as e:
        return f"Ошибка чтения: {e}"

# ================= ФУНКЦИЯ АНАЛИЗА =================
def analyze(file_path: Path, text: str) -> FileAction:
    ext = file_path.suffix.lower()
    
    # Улучшенный промпт с правилами сортировки (как в первом коде)
    prompt = """Ты агент-секретарь. Проанализируй документ и верни JSON.
    
ПРАВИЛА:
1. category: Выбери ТОЛЬКО из [Счет, Договор, Архив/Мем, Неизвестно]
2. target_folder: Выбери ТОЛЬКО из [Счета, Договоры, Архив, Требует_внимания]
3. Если это счет — извлеки дату оплаты в deadline (формат ГГГГ-ММ-ДД)
4. Если не уверен — category=Неизвестно, target_folder=Требует_внимания
5. ЗАПРЕЩЕНО выдумывать свои категории или папки!

ПРАВИЛА СОРТИРОВКИ:
1. СЧЕТА: Если есть суммы, реквизиты, фразы "Оплатить до", "Счет №". -> Папка "Счета"
2. ДОГОВОРЫ: Если есть условия, фразы "Договор", "Акт", "Стороны обязуются". -> Папка "Договоры"
3. АРХИВ: Если это справочная информация (ГОСТы, СНиПы, инструкции, регламенты, прайс-листы), презентации, реклама, мемы, ИЛИ картинки БЕЗ финансовых данных. -> Папка "Архив"
4. ТРЕБУЕТ_ВНИМАНИЯ: Только если текст вообще нечитаем, файл поврежден или ты абсолютно не понимаешь суть. -> Папка "Требует_внимания" """
    
    messages = [{'role': 'system', 'content': prompt}]
    
    try:
        # Если это картинка — отправляем её напрямую в нейросеть через base64
        if ext in ['.png', '.jpg', '.jpeg']:
            with open(file_path, "rb") as img:
                b64 = base64.b64encode(img.read()).decode('utf-8')
            messages.append({
                'role': 'user', 
                'content': "Проанализируй это изображение. Это счет, договор, ГОСТ или мем? Извлеки дату и название компании, если есть.", 
                'images': [b64]
            })
        else:
            # Для текстовых файлов отправляем извлеченный текст
            messages.append({
                'role': 'user', 
                'content': f"Файл: {file_path.name}\nТекст:\n{text[:3000]}"
            })

        # Используем зрячую модель qwen2.5vl:7b
        resp = ollama.chat(
            model='qwen2.5vl:7b', 
            messages=messages, 
            format=FileAction.model_json_schema()
        )
        return FileAction.model_validate_json(resp['message']['content'])
    
    except Exception as e:
        logging.error(f"Ошибка валидации для {file_path.name}: {e}")
        return FileAction(
            category=Category.UNKNOWN, 
            target_folder=TargetFolder.REVIEW, 
            new_filename=file_path.name,
            reason=f"Сбой ИИ или валидации: {str(e)}"
        )

# ================= ФУНКЦИЯ ИСПОЛНЕНИЯ =================
def execute(file_path: Path, action: FileAction):
    # Папки создаются внутри WORK_DIR
    target = WORK_DIR / action.target_folder.value
    
    # Создаем папку, если её нет
    target.mkdir(parents=True, exist_ok=True)
    
    final = target / action.new_filename
    counter = 1
    while final.exists():
        final = target / f"{Path(action.new_filename).stem}_{counter}{Path(action.new_filename).suffix}"
        counter += 1
    
    try:
        file_path.rename(final)
        # Используем .value для получения строки из Enum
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
        
        print(f"\n🔍 Новый файл: {fp.name}")
        time.sleep(2)
        
        print("📖 Читаю...")
        text = extract_text(fp)
        
        print("🧠 Анализирую (Vision/Text)...")
        action = analyze(fp, text)
        
        # Используем .value для вывода строк из Enum
        print(f"💡 Решение: {action.category.value} -> {action.target_folder.value}")
        
        execute(fp, action)

# ================= ТОЧКА ВХОДА =================
if __name__ == "__main__":
    print(f"🚀 Агент Vision (Pydantic) запущен. Папка: {INBOX_DIR}")
    
    # Убеждаемся, что папка "Входящие" существует
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    
    obs = Observer()
    obs.schedule(Handler(), str(INBOX_DIR), recursive=False)
    obs.start()
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt:
        obs.stop()
    obs.join()