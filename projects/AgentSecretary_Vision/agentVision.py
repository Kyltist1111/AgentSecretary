import os, time, logging, base64, fitz, docx
from pathlib import Path
from typing import Optional
import ollama
from pydantic import BaseModel, Field
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

BASE_DIR = Path(__file__).parent.resolve()
WORK_DIR = BASE_DIR / "Папки для работы"
INBOX_DIR = WORK_DIR / "Входящие"
WORK_DIR.mkdir(exist_ok=True)
(WORK_DIR / "Логи").mkdir(parents=True, exist_ok=True)

logging.basicConfig(filename=WORK_DIR / "Логи" / "agentVision.log", level=logging.INFO, format="%(asctime)s - %(message)s", encoding='utf-8')

class FileAction(BaseModel):
    category: str = Field(description="Категория: 'Счет', 'Договор', 'Архив/Мем', 'Неизвестно'")
    target_folder: str = Field(description="Имя папки: 'Счета', 'Договоры', 'Архив', 'Требует_внимания'")
    new_filename: str = Field(description="Новое имя файла с расширением. Пример: 'Счет_ООО_Ромашка_2024-10-25.pdf'")
    deadline: Optional[str] = Field(default=None, description="Дата дедлайна в формате ГГГГ-ММ-ДД")
    reason: str = Field(description="Краткое объяснение решения (1-2 предложения)")

def extract_text(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    try:
        if ext in ['.txt', '.md']: return file_path.read_text(encoding='utf-8')
        elif ext == '.docx': return "\n".join([p.text for p in docx.Document(file_path).paragraphs])
        elif ext == '.pdf':
            doc = fitz.open(file_path)
            text = "\n".join([page.get_text() for page in doc])
            doc.close()
            return text if len(text.strip()) > 50 else "PDF пуст или это скан"
        elif ext in ['.png', '.jpg', '.jpeg']:
            return "" 
        return "Неподдерживаемый формат"
    except Exception as e:
        return f"Ошибка чтения: {e}"

def analyze(file_path: Path, text: str) -> FileAction:
    ext = file_path.suffix.lower()
    prompt = "Ты агент-секретарь. Проанализируй документ. СТРОГО ИСПОЛЬЗУЙ ТОЛЬКО ОДНУ ИЗ ЭТИХ ПАПЕК: 'Счета'," \
    " 'Договоры', 'Архив', 'Требует_внимания'. ЗАПРЕЩЕНО выдумывать свои папки, использовать слэши (/) или " \
    "создавать вложенные папки. Если не уверен - используй 'Требует_внимания'."
    messages = [{'role': 'system', 'content': prompt}]
    
    try:
        if ext in ['.png', '.jpg', '.jpeg']:
            with open(file_path, "rb") as img:
                b64 = base64.b64encode(img.read()).decode('utf-8')
            messages.append({'role': 'user', 'content': "Проанализируй это изображение. "
            "Это счет, договор или мем? Извлеки дату и название компании.", 'images': [b64]})
        else:
            messages.append({'role': 'user', 'content': f"Файл: {file_path.name}\nТекст:\n{text[:3000]}"})

        resp = ollama.chat(model='qwen2.5vl:7b', messages=messages, format=FileAction.model_json_schema())
        return FileAction.model_validate_json(resp['message']['content'])
    except Exception as e:
        return FileAction(category="Неизвестно", target_folder="Требует_внимания", new_filename=file_path.name, reason=f"Сбой ИИ: {e}")

def execute(file_path: Path, action: FileAction):
    target = WORK_DIR / action.target_folder
    target.mkdir(parents=True, exist_ok=True)
    final = target / action.new_filename
    counter = 1
    while final.exists():
        final = target / f"{Path(action.new_filename).stem}_{counter}{Path(action.new_filename).suffix}"
        counter += 1
    try:
        file_path.rename(final)
        msg = f"Файл {file_path.name} обработан: помещен в {action.target_folder}, причина: {action.reason}"
        logging.info(msg)
        print(f"✅ {msg}")
    except Exception as e:
        logging.error(f"Ошибка перемещения: {e}")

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
        print(f"💡 Решение: {action.category} -> {action.target_folder}")
        execute(fp, action)

if __name__ == "__main__":
    print(f"🚀 Агент Vision запущен. Папка: {INBOX_DIR}")
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    obs = Observer()
    obs.schedule(Handler(), str(INBOX_DIR), recursive=False)
    obs.start()
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt:
        obs.stop()
    obs.join()