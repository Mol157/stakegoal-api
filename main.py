import os
import uuid
import sqlite3
import aiohttp
from fastapi import FastAPI, Form, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# API ключ строго из переменной окружения, без fallback-значения
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
if not OPENROUTER_API_KEY:
    raise RuntimeError("Не задан OPENROUTER_API_KEY в переменных окружения")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

def get_db():
    conn = sqlite3.connect("db.sqlite")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""CREATE TABLE IF NOT EXISTS bots (
        id TEXT PRIMARY KEY,
        name TEXT,
        welcome TEXT,
        system_prompt TEXT,
        knowledge_text TEXT DEFAULT '',
        created_at TEXT
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        bot_id TEXT,
        role TEXT,
        content TEXT,
        timestamp REAL
    )""")
    conn.commit()
    conn.close()

@app.on_event("startup")
def startup():
    init_db()

def get_bot(bot_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

def save_bot(bot_id, name, welcome, system_prompt):
    conn = get_db()
    conn.execute(
        "INSERT INTO bots (id, name, welcome, system_prompt, created_at) VALUES (?,?,?,?,?)",
        (bot_id, name, welcome, system_prompt, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def update_knowledge(bot_id, text):
    conn = get_db()
    conn.execute("UPDATE bots SET knowledge_text=? WHERE id=?", (text, bot_id))
    conn.commit()
    conn.close()

def get_history(bot_id, limit=10):
    conn = get_db()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE bot_id=? ORDER BY id DESC LIMIT ?",
        (bot_id, limit)
    ).fetchall()
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

def add_message(bot_id, role, content):
    conn = get_db()
    conn.execute(
        "INSERT INTO messages (bot_id, role, content, timestamp) VALUES (?,?,?,?)",
        (bot_id, role, content, datetime.now().timestamp())
    )
    conn.commit()
    conn.close()

async def ask_ai(bot_id, user_message):
    bot = get_bot(bot_id)
    if not bot:
        return "Бот не найден."

    system_prompt = bot["system_prompt"] or "Ты полезный ассистент."
    knowledge = bot.get("knowledge_text", "")
    if knowledge:
        system_prompt += "\n\nБаза знаний:\n" + knowledge

    history = get_history(bot_id, 20)
    messages = [{"role": "system", "content": system_prompt}]
    messages += history
    messages.append({"role": "user", "content": user_message})

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://stakegoal.ru",
        "X-Title": "StakeGoal AI"
    }
    payload = {
        "model": "openai/gpt-4o-mini",
        "messages": messages,
        "temperature": 0.7
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(OPENROUTER_URL, json=payload, headers=headers) as resp:
            if resp.status == 200:
                data = await resp.json()
                reply = data["choices"][0]["message"]["content"]
                add_message(bot_id, "user", user_message)
                add_message(bot_id, "assistant", reply)
                return reply
            else:
                return "Извините, ошибка AI."

@app.post("/create-bot")
async def create_bot(
    name: str = Form(...),
    niche: str = Form(""),
    welcome: str = Form("Здравствуйте! Я AI-ассистент."),
    prompt: str = Form(...)
):
    bot_id = str(uuid.uuid4())[:8]
    system_prompt = prompt
    if niche:
        system_prompt = f"Ниша: {niche}. " + prompt
    save_bot(bot_id, name, welcome, system_prompt)
    return {"success": True, "bot_id": bot_id, "message": "Бот создан"}

@app.post("/upload-knowledge")
async def upload_knowledge(bot_id: str = Form(...), file: UploadFile = File(...)):
    content = await file.read()
    text = ""
    if file.filename.endswith(".txt"):
        text = content.decode("utf-8", errors="ignore")
    else:
        text = "[Файл не текстовый, загрузите .txt]"
    update_knowledge(bot_id, text)
    return {"success": True, "message": "База знаний обновлена"}

@app.post("/api/chat/{bot_id}")
async def chat(bot_id: str, message: str = Form("")):
    if not message:
        return {"reply": "Введите сообщение."}
    reply = await ask_ai(bot_id, message)
    return {"reply": reply}

@app.get("/")
def root():
    return {"status": "ok"}
