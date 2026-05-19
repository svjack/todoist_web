import os
import json
import time
import sqlite3
import requests
from datetime import datetime, date, timedelta
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.requests import Request
from pydantic import BaseModel
from typing import Optional, List

DB_PATH = os.path.join(os.path.dirname(__file__), "todoist.db")
TOKEN_FILE = os.path.join(os.path.dirname(__file__), "token.json")
TODOIST_API = "https://api.todoist.com"

app = FastAPI(title="Todoist Web")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            description TEXT DEFAULT '',
            priority INTEGER DEFAULT 1,
            due_date TEXT,
            labels TEXT DEFAULT '[]',
            project_id TEXT DEFAULT 'inbox',
            completed INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            color TEXT DEFAULT '#ff6b6b',
            sort_order INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS token_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_prefix TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );
    """)
    conn.commit()

    cur = conn.execute("SELECT COUNT(*) as cnt FROM projects")
    if cur.fetchone()["cnt"] == 0:
        projects = [
            ("inbox", "收件箱", "#b8255f", 0),
            ("work", "工作", "#246fe0", 1),
            ("personal", "个人", "#369307", 2),
            ("shopping", "购物", "#f48318", 3),
        ]
        conn.executemany(
            "INSERT INTO projects (id, name, color, sort_order) VALUES (?, ?, ?, ?)",
            projects,
        )

    cur = conn.execute("SELECT COUNT(*) as cnt FROM tasks")
    if cur.fetchone()["cnt"] == 0:
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        next_week = (date.today() + timedelta(days=5)).isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        tasks = [
            ("评审项目方案", "仔细审阅 Q3 提案并给出反馈意见", 3, today, '["工作"]', "work"),
            ("买日用品", "牛奶、鸡蛋、面包、蔬菜、水果", 2, tomorrow, '["个人", "购物"]', "shopping"),
            ("团队站会", "每天早上 10 点同步进度", 1, today, '["工作"]', "work"),
            ("读《代码整洁之道》", "完成第 5-7 章阅读", 1, None, '["个人"]', "personal"),
            ("准备 Q2 汇报", "季度汇报演示文稿", 1, next_week, '["工作"]', "work"),
            ("联系水管工", "厨房水槽漏水 - 紧急", 4, today, '["个人"]', "inbox"),
            ("更新简历", "添加最近的项目经验", 2, None, '["个人"]', "personal"),
            ("研究度假方案", "查看暑期机票和酒店信息", 2, None, '["个人"]', "personal"),
            ("修复登录会话 Bug", "用户报告的会话超时问题", 4, today, '["工作"]', "work"),
            ("交电费", "月底前需缴费", 3, tomorrow, '["个人"]', "inbox"),
            ("提交报销单", "上个月的差旅费用报销", 3, yesterday, '["工作"]', "work"),
            ("订购新显示器", "需要 4K 显示器用于开发", 1, None, '["工作", "个人"]', "work"),
        ]
        conn.executemany(
            "INSERT INTO tasks (content, description, priority, due_date, labels, project_id) VALUES (?, ?, ?, ?, ?, ?)",
            tasks,
        )
    conn.commit()
    conn.close()

def load_token():
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            data = json.load(f)
            return data.get("token")
    return None

def save_token(token: str):
    with open(TOKEN_FILE, "w") as f:
        json.dump({"token": token, "updated_at": datetime.now().isoformat()}, f)

# ---------- models ----------
class TaskCreate(BaseModel):
    content: str
    description: str = ""
    priority: int = 1
    due_date: Optional[str] = None
    labels: List[str] = []
    project_id: str = "inbox"

class TaskUpdate(BaseModel):
    content: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = None
    due_date: Optional[str] = None
    labels: Optional[List[str]] = None
    project_id: Optional[str] = None
    completed: Optional[int] = None

class TokenUpdate(BaseModel):
    token: str

# ---------- routes ----------
@app.on_event("startup")
def startup():
    init_db()

@app.get("/", response_class=HTMLResponse)
async def index():
    with open(os.path.join(os.path.dirname(__file__), "templates", "index.html")) as f:
        return HTMLResponse(f.read())

@app.get("/api/tasks")
async def list_tasks(project_id: Optional[str] = None):
    conn = get_db()
    if project_id:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE project_id = ? ORDER BY priority DESC, created_at DESC",
            (project_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM tasks ORDER BY priority DESC, created_at DESC"
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/api/tasks/{task_id}")
async def get_task(task_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Task not found")
    return dict(row)

@app.post("/api/tasks")
async def create_task(task: TaskCreate):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO tasks (content, description, priority, due_date, labels, project_id) VALUES (?, ?, ?, ?, ?, ?)",
        (task.content, task.description, task.priority, task.due_date, json.dumps(task.labels), task.project_id),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
    conn.close()
    return dict(row)

@app.put("/api/tasks/{task_id}")
async def update_task(task_id: int, task: TaskUpdate):
    conn = get_db()
    existing = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(404, "Task not found")

    updates = {}
    for field in ["content", "description", "priority", "due_date", "project_id", "completed"]:
        val = getattr(task, field, None)
        if val is not None:
            updates[field] = val
    if task.labels is not None:
        updates["labels"] = json.dumps(task.labels)
    if updates:
        updates["updated_at"] = datetime.now().isoformat()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(
            f"UPDATE tasks SET {set_clause} WHERE id = ?",
            (*updates.values(), task_id),
        )
        conn.commit()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    conn.close()
    return dict(row)

@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: int):
    conn = get_db()
    cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "Task not found")
    return {"ok": True}

@app.get("/api/projects")
async def list_projects():
    conn = get_db()
    rows = conn.execute("SELECT * FROM projects ORDER BY sort_order").fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/projects")
async def create_project(data: dict):
    conn = get_db()
    conn.execute(
        "INSERT INTO projects (id, name, color, sort_order) VALUES (?, ?, ?, ?)",
        (data["id"], data["name"], data.get("color", "#ff6b6b"), data.get("sort_order", 0)),
    )
    conn.commit()
    conn.close()
    return {"ok": True}

# --- Token management ---
@app.get("/api/token")
async def get_token():
    token = load_token()
    return {"token": token, "has_token": token is not None}

@app.post("/api/token")
async def update_token(data: TokenUpdate):
    save_token(data.token)
    conn = get_db()
    conn.execute(
        "INSERT INTO token_history (token_prefix) VALUES (?)",
        (data.token[:12] + "...",),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "message": "Token saved"}

@app.delete("/api/token")
async def delete_token():
    if os.path.exists(TOKEN_FILE):
        os.remove(TOKEN_FILE)
    return {"ok": True, "message": "Token cleared"}

@app.post("/api/token/test")
async def test_token(data: TokenUpdate):
    try:
        resp = requests.get(
            f"{TODOIST_API}/api/v1/user",
            headers={"Authorization": f"Bearer {data.token}"},
            timeout=10,
        )
        if resp.status_code == 200:
            user = resp.json()
            return {"ok": True, "user": user.get("email", "unknown")}
        elif resp.status_code == 401:
            return {"ok": False, "message": "Token expired or invalid (401)"}
        elif resp.status_code == 403:
            return {"ok": False, "message": "Token forbidden (403)"}
        else:
            return {"ok": False, "message": f"Unexpected response: {resp.status_code}"}
    except requests.exceptions.RequestException as e:
        return {"ok": False, "message": f"Connection error: {str(e)}"}

# --- Proxy to real Todoist API ---
@app.get("/api/todoist/user")
async def proxy_get_user():
    token = load_token()
    if not token:
        raise HTTPException(400, "No API token set")
    resp = requests.get(
        f"{TODOIST_API}/api/v1/user",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    )
    return JSONResponse(content=resp.json(), status_code=resp.status_code)

@app.get("/api/todoist/sync")
async def proxy_sync():
    token = load_token()
    if not token:
        raise HTTPException(400, "No API token set")
    resp = requests.post(
        f"{TODOIST_API}/api/v1/sync",
        headers={"Authorization": f"Bearer {token}"},
        json={"sync_token": "*", "resource_types": ["all"]},
        timeout=15,
    )
    return JSONResponse(content=resp.json(), status_code=resp.status_code)

# --- Stats ---
@app.get("/api/stats")
async def get_stats():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) as c FROM tasks").fetchone()["c"]
    completed = conn.execute("SELECT COUNT(*) as c FROM tasks WHERE completed = 1").fetchone()["c"]
    active = conn.execute("SELECT COUNT(*) as c FROM tasks WHERE completed = 0").fetchone()["c"]
    high_priority = conn.execute("SELECT COUNT(*) as c FROM tasks WHERE priority >= 3 AND completed = 0").fetchone()["c"]
    conn.close()
    return {
        "total": total,
        "completed": completed,
        "active": active,
        "high_priority": high_priority,
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=7860)
