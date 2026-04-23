from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
import psycopg2
import psycopg2.extras
import hashlib
import os

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("SECRET_KEY", "diary-secret-key-2024"))
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

DATABASE_URL = os.environ.get("DATABASE_URL")

def get_db():
    conn = psycopg2.connect(DATABASE_URL, sslmode="require")
    conn.autocommit = False
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS entries (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            content TEXT NOT NULL,
            mood TEXT DEFAULT 'neutral',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def get_current_user(request: Request):
    return request.session.get("user")

@app.on_event("startup")
async def startup():
    init_db()

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    return RedirectResponse(url="/diary" if get_current_user(request) else "/login", status_code=302)

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/diary", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})

@app.post("/login", response_class=HTMLResponse)
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM users WHERE username = %s AND password = %s",
                (username, hash_password(password)))
    user = cur.fetchone()
    cur.close(); conn.close()
    if user:
        request.session["user"] = {"id": user["id"], "username": user["username"]}
        return RedirectResponse(url="/diary", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid username or password"})

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request, "error": None})

@app.post("/register", response_class=HTMLResponse)
async def register(request: Request, username: str = Form(...), password: str = Form(...)):
    if len(username) < 3:
        return templates.TemplateResponse("register.html", {"request": request, "error": "Username must be at least 3 characters"})
    if len(password) < 4:
        return templates.TemplateResponse("register.html", {"request": request, "error": "Password must be at least 4 characters"})
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO users (username, password) VALUES (%s, %s)", (username, hash_password(password)))
        conn.commit()
        cur.close(); conn.close()
        return RedirectResponse(url="/login?registered=1", status_code=302)
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close(); conn.close()
        return templates.TemplateResponse("register.html", {"request": request, "error": "Username already taken"})

@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)

@app.get("/diary", response_class=HTMLResponse)
async def diary(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM entries WHERE user_id = %s ORDER BY created_at DESC", (user["id"],))
    entries = [dict(e) for e in cur.fetchall()]
    cur.close(); conn.close()
    for e in entries:
        if e.get("created_at"):
            e["created_at"] = str(e["created_at"])
        if e.get("updated_at"):
            e["updated_at"] = str(e["updated_at"])
    return templates.TemplateResponse("diary.html", {"request": request, "user": user, "entries": entries})

@app.post("/entry/new")
async def new_entry(request: Request, content: str = Form(...), mood: str = Form("neutral")):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if content.strip():
        conn = get_db()
        cur = conn.cursor()
        cur.execute("INSERT INTO entries (user_id, content, mood) VALUES (%s, %s, %s)",
                    (user["id"], content.strip(), mood))
        conn.commit()
        cur.close(); conn.close()
    return RedirectResponse(url="/diary", status_code=302)

@app.post("/entry/delete/{entry_id}")
async def delete_entry(entry_id: int, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM entries WHERE id = %s AND user_id = %s", (entry_id, user["id"]))
    conn.commit()
    cur.close(); conn.close()
    return RedirectResponse(url="/diary", status_code=302)

@app.get("/entry/edit/{entry_id}", response_class=HTMLResponse)
async def edit_entry_page(entry_id: int, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM entries WHERE id = %s AND user_id = %s", (entry_id, user["id"]))
    entry = cur.fetchone()
    cur.close(); conn.close()
    if not entry:
        return RedirectResponse(url="/diary", status_code=302)
    entry = dict(entry)
    entry["created_at"] = str(entry["created_at"])
    return templates.TemplateResponse("edit.html", {"request": request, "user": user, "entry": entry})

@app.post("/entry/edit/{entry_id}")
async def edit_entry(entry_id: int, request: Request, content: str = Form(...), mood: str = Form("neutral")):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE entries SET content = %s, mood = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s AND user_id = %s",
        (content.strip(), mood, entry_id, user["id"])
    )
    conn.commit()
    cur.close(); conn.close()
    return RedirectResponse(url="/diary", status_code=302)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)