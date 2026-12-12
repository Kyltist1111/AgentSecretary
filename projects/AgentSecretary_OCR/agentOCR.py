# Импортируем библиотеки (инструменты), которые нужны для работы программы
import os                    # Работа с операционной системой (файлы, папки)
import time                  # Работа со временем (например, паузы в коде)
import logging               # Запись логов (журнала событий) в файл
import pytesseract           # Программа для распознавания текста с картинок (OCR)
import fitz                  # Библиотека PyMuPDF для чтения PDF-файлов
import docx                  # Библиотека для чтения Word-документов (.docx)

# Дополнительные инструменты
from pathlib import Path     # Удобная работа с путями к файлам и папкам
from typing import Optional  # Позволяет указывать, что значение может быть пустым (None)
from PIL import Image        # Библиотека для работы с картинками (открывать изображения)
import ollama                # Библиотека для общения с локальной нейросетью Ollama
from pydantic import BaseModel, Field                   # Создание строгих схем данных (чтобы ИИ отвечал в JSON)
from watchdog.observers import Observer                 # Слежение за папкой (уведомляет о новых файлах)
from watchdog.events import FileSystemEventHandler      # Обработчик событий файловой системы

BASE_DIR = Path(__file__).parent.resolve() # Path(__file__) — путь к текущему файлу, .parent — папка выше, .resolve() — полный абсолютный путь
WORK_DIR = BASE_DIR / "Папки для работы"
INBOX_DIR = WORK_DIR / "Входящие" #"Входящие", чтобы определить за чем следить

# Создаем папку "Папки для работы", если её нет (автоматически при запуске)
WORK_DIR.mkdir(exist_ok=True)
(WORK_DIR / "Логи").mkdir(parents=True, exist_ok=True)

pytesseract.pytesseract.tesseract_cmd = str((BASE_DIR.parent.parent / "tools" / "Tesseract-OCR" / "tesseract.exe").resolve()) # путь к тесеракт

# filename — куда писать логи, level — уровень важности (INFO = обычная информация)
# format — формат каждой строки лога (время + сообщение)
# encoding='utf-8' — чтобы русские буквы в логе не превращались в кракозябры
logging.basicConfig(filename=WORK_DIR / "Логи" / "agentOCR.log", level=logging.INFO, format="%(asctime)s - %(message)s", encoding='utf-8')

# Благодаря Pydantic, модель физически не сможет выдать бред — только валидный JSON
class FileAction(BaseModel):
    category: str = Field(description="Категория: 'Счет', 'Договор', 'Архив/Мем', 'Неизвестно'") # какой документ
    target_folder: str = Field(description="Имя папки: 'Счета', 'Договоры', 'Архив', 'Требует_внимания'") # в какую папку положить
    new_filename: str = Field(description="Новое имя файла с расширением. Пример: 'Счет_ООО_Ромашка_2024-10-25.pdf'") # пример нового названия дока
    deadline: Optional[str] = Field(default=None, description="Дата дедлайна в формате ГГГГ-ММ-ДД")
    reason: str = Field(description="Краткое объяснение решения (1-2 предложения)")

# Эта функция принимает путь к файлу и возвращает извлеченный из него текст
def extract_text(file_path: Path) -> str:
    ext = file_path.suffix.lower() # получить расширение файла
    try:
        if ext in ['.txt', '.md']: # Если это обычный текстовый файл или markdown,
            return file_path.read_text(encoding='utf-8') # читаем в кодировке UTF-8
        elif ext == '.docx':  # Если ворд
            return "\n".join([p.text for p in docx.Document(file_path).paragraphs]) # открываем документ и собираем текст из всех параграфов в одну строку через перенос
        elif ext == '.pdf': # пдф файл
            doc = fitz.open(file_path) # открыть пдф
            text = "\n".join([page.get_text() for page in doc]) # собрать текст со всех страниц в одну строку
            doc.close() # закрыть пдф, чтобы места не занимать
            return text if len(text.strip()) > 50 else "PDF пуст или это скан"
        elif ext in ['.png', '.jpg', '.jpeg']: # это картинка
            return pytesseract.image_to_string(Image.open(file_path), lang='rus+eng') # распознает текст на русском и на английском через тесеракт
        return "Неподдерживаемый формат"
    except Exception as e:
        return f"Ошибка чтения: {e}"

# Эта функция отправляет текст в нейросеть и получает от неё решение в формате JSON
def analyze(file_path: Path, text: str) -> FileAction:
    prompt = "Ты агент-секретарь. Проанализируй текст. Если это счет, извлеки дату оплаты. Если мем/скриншот без реквизитов — в Архив. Если не уверен — в Требует_внимания. ДРУГИЕ ПАПКИ ИСПОЛЬЗОВАТЬ ИЛИ СОЗДАВАТЬ НЕЛЬЗЯ!"
    try:
        resp = ollama.chat( # Отправка запроса в Ollama
            model='qwen2.5:7b', 
            messages=[
                {'role': 'system', 'content': prompt}, # отправка промта
                {'role': 'user', 'content': f"Файл: {file_path.name}\nТекст:\n{text[:3000]}"} # отправка текста из дока (3к символов, чтобы не перегружать модель)
                ], 
            format=FileAction.model_json_schema()) # Заставить модель вернуть ответ строго в формате JSON по схеме FileAction
        return FileAction.model_validate_json(resp['message']['content']) # Берем ответ модели (строку JSON) и превращаем в объект FileAction
    except Exception as e:
        return FileAction(category="Неизвестно", target_folder="Требует_внимания", new_filename=file_path.name, reason=f"Сбой ИИ: {e}")

# Эта функция берет решение ИИ и физически перемещает файл в нужную папку
def execute(file_path: Path, action: FileAction):
    target = WORK_DIR / action.target_folder # Формируем путь к целевой папке (например, D:\...\AgentSecretary_OCR\Счета)
    target.mkdir(parents=True, exist_ok=True) # создать одну из 4х папок, если их нет, а нужна
    final = target / action.new_filename # путь к новому файлу (папка + имя.расширение)
    counter = 1 # если такой файл есть, то добавить (1) и тд
    while final.exists():  # Пока файл с таким именем существует в папке
        final = target / f"{Path(action.new_filename).stem}_{counter}{Path(action.new_filename).suffix}" # Берем имя файла без расширения (stem) и само расширение (suffix)
        counter += 1
    try: # Пробуем переместить файл
        file_path.rename(final) # это так же перемещение
        msg = f"Файл {file_path.name} обработан: помещен в {action.target_folder}, причина: {action.reason}" # сообщение для лога
        logging.info(msg) # Записываем сообщение в файл agent.log
        print(f"✅ {msg}") # Дублируем сообщение в консоль
    except Exception as e: # Если переместить не удалось (например, файл заблокирован другой программой)
        logging.error(f"Ошибка перемещения: {e}")

# Создаем класс Handler, который реагирует на появление новых файлов
class Handler(FileSystemEventHandler):
    def on_created(self, event): # Этот метод вызывается автоматически, когда в папке появляется новый файл
        if event.is_directory: return # Если появилось не файл, а папка — игнорируем
        fp = Path(event.src_path) # Получаем путь к новому файлу
        if fp.name.startswith('~$') or fp.suffix.lower() == '.tmp': return # Игнорируем временные файлы Microsoft Office (они начинаются с ~$) и временные файлы с расширением .tmp
        print(f"\n Новый файл: {fp.name}") # Выводим в консоль, что обнаружили новый файл
        time.sleep(2) # немного подождать, чтобы файл полностью записался на диск, иначе сломается
        
        print("📖 Читаю...") # этап работы
        text = extract_text(fp) # Вызываем функцию чтения текста из файла
        
        print("🧠 Анализирую...") # этап работы
        action = analyze(fp, text) # Вызываем функцию анализа — отправляем текст в ИИ и получаем решение
        
        print(f"💡 Решение: {action.category} -> {action.target_folder}")  # Выводим решение ИИ в консоль
        execute(fp, action) # Вызываем функцию перемещения файла согласно решению

# ================= ТОЧКА ВХОДА (ЗАПУСК ПРОГРАММЫ) =================
# Этот блок выполняется только если запустить файл напрямую (python agent.py)
# Если этот файл импортируют как модуль в другой код, этот блок не выполнится
if __name__ == "__main__":
    print(f"🚀 Агент OCR запущен. Папка: {INBOX_DIR}")
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    obs = Observer() # Создаем наблюдатель (Observer) — он будет следить за папкой в фоне
    obs.schedule(Handler(), str(INBOX_DIR), recursive=False) # используй Handler, не следи за подпапками, только папка "Входящие"
    obs.start() # запуск наблюдателя
    try:
        while True: time.sleep(1) # Вечный цикл: каждую секунду ничего не делать, просто держать программу запущенной
    except KeyboardInterrupt: # Если пользователь нажал Ctrl+C (хочет остановить программу)
        obs.stop() # Останавливаем наблюдатель
    obs.join() # Ждем, пока наблюдатель полностью завершит работу