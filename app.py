"""AFG-CodeLab classroom pilot. Run python3 app.py --help."""
import argparse
import ast
import csv
import hashlib
import html
import io
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server, WSGIRequestHandler

import languages
import campus
import tutor
from content import MODULES, TASKS
from engine import XP, decide

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("AFG_DB", ROOT / "classroom.sqlite3"))
VERSION = "1.3"
SESSIONS = {}
SCHEMA = """
CREATE TABLE IF NOT EXISTS teacher_login (
 login TEXT PRIMARY KEY CHECK(login='ADMIN'), verifier TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS student (
 pid TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
 arm TEXT NOT NULL CHECK (arm IN ('static','afg')), research INTEGER NOT NULL,
 current INTEGER NOT NULL DEFAULT 1, level INTEGER NOT NULL DEFAULT 1,
 streak INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS work (
 pid TEXT REFERENCES student(pid) ON DELETE CASCADE, task INTEGER, level INTEGER NOT NULL,
 hints INTEGER DEFAULT 0, tries INTEGER DEFAULT 0, state TEXT DEFAULT 'open',
 code TEXT DEFAULT '', reflection TEXT DEFAULT '', feedback TEXT DEFAULT '',
 score INTEGER, mastery REAL, next_level INTEGER, reason TEXT, xp INTEGER DEFAULT 0,
 PRIMARY KEY(pid,task));
CREATE TABLE IF NOT EXISTS event (
 id INTEGER PRIMARY KEY, utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 pid TEXT REFERENCES student(pid) ON DELETE CASCADE, task INTEGER,
 kind TEXT NOT NULL, value TEXT NOT NULL, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tutor_turn (
 pid TEXT REFERENCES student(pid) ON DELETE CASCADE, task INTEGER, n INTEGER, level INTEGER NOT NULL,
 utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), model TEXT NOT NULL,
 question TEXT NOT NULL, answer TEXT NOT NULL, PRIMARY KEY(pid,task,n));
"""
CSS = """*{box-sizing:border-box}body{margin:0;background:#f6f6f1;color:#173439;font:17px/1.55 system-ui,sans-serif}
main{max-width:900px;margin:auto;padding:30px 24px 60px}header{border-bottom:2px solid #267265;padding:10px 0;display:flex;justify-content:space-between;align-items:center}
h1,h2{line-height:1.17}h1{font:600 clamp(30px,5vw,46px)/1.12 Georgia,serif}h2{margin-top:30px}
section,fieldset{background:white;border:1px solid #ced8d1;border-radius:9px;padding:17px;margin:16px 0}
button,a{color:#115952}button{border:1px solid #175c50;background:#175c50;color:white;border-radius:5px;padding:9px 16px;font:inherit;cursor:pointer}
label{display:block;margin:10px 0}input,textarea{font:inherit;width:100%;padding:8px}textarea,pre,code{font-family:ui-monospace,monospace}pre{white-space:pre-wrap;overflow-wrap:anywhere}table{border-collapse:collapse}td,th{padding:6px 9px;border-bottom:1px solid #ced8d1;text-align:left}.scroll{overflow:auto}small{color:#3d5e56}header form{margin:0}
"""
E = lambda x: html.escape(str(x), quote=True)


def dbconnect():
    conn = sqlite3.connect(DB, timeout=12)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return f"pbkdf2${salt}${key.hex()}"


def authenticate(conn, username, password):
    pid = username.strip().upper()
    if pid == "ADMIN":
        row = conn.execute("SELECT verifier FROM teacher_login WHERE login=?", (pid,)).fetchone()
    else:
        row = conn.execute("SELECT token_hash FROM student WHERE pid=?", (pid,)).fetchone()
    if row:
        stored = row[0]
        if stored.startswith("pbkdf2$"):
            candidate = password_hash(password, stored.split("$")[1])
        else:
            candidate = digest(password)
        if secrets.compare_digest(candidate, stored):
            if not stored.startswith("pbkdf2$"):
                with conn:
                    conn.execute("UPDATE student SET token_hash=? WHERE pid=? AND token_hash=?",
                                 (password_hash(password), pid, stored))
            return pid
    return None


def setup_teacher(conn, reset=False):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not reset and conn.execute("SELECT 1 FROM teacher_login").fetchone():
            return None
        password = secrets.token_urlsafe(15)
        conn.execute("INSERT OR REPLACE INTO teacher_login VALUES('ADMIN',?)", (password_hash(password),))
        return password


def event(conn, pid, task, kind, value):
    conn.execute("INSERT INTO event(pid,task,kind,value,version) VALUES(?,?,?,?,?)",
                 (pid, task, kind, str(value), VERSION))


def enroll(conn, pid, arm, research):
    if not re.fullmatch(r"[A-Z][A-Z0-9_-]{2,19}", pid) or pid == "ADMIN":
        raise ValueError("Используйте код из 3–20 символов A–Z, 0–9, _ или -, начиная с буквы.")
    token = secrets.token_urlsafe(9)
    conn.execute("INSERT INTO student(pid,token_hash,arm,research) VALUES(?,?,?,?)",
                 (pid, password_hash(token), arm, research))
    conn.execute("INSERT INTO work(pid,task,level) VALUES(?,1,1)", (pid,))
    event(conn, pid, 1, "enrolled", arm)
    return token


def form(action, fields, label, csrf="", extras=None):
    hidden = {"action": action, "csrf": csrf, **(extras or {})}
    inputs = "".join(f'<input type="hidden" name="{E(k)}" value="{E(v)}">' for k,v in hidden.items())
    return f'<form method="post" action="./">{inputs}{fields}<button>{E(label)}</button></form>'


def shell(body, csrf="", pid="", path="/", base="/", bridge=""):
    logout = form("logout","","Шығу",csrf) if csrf else ""
    brand = '<a class="brand" href="./"><b>⌁</b> CodeLab</a>'
    frame = campus.navigation(path,logout,pid) + '<main>' if pid else f'<main><header>{brand}{logout}</header>'
    mobile = f'<div class="mobile-exit">{logout}</div>' if pid else ''
    switch = '<div class="languages" role="group" aria-label="Тіл / Язык"><button type="button" data-lang="kk" lang="kk">Қазақша</button><button type="button" data-lang="ru" lang="ru">Русский</button></div>'
    dictionary = languages.page_dictionary(frame+body+mobile)
    return (f'<!doctype html><html lang="kk"><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><base href="{E(base)}"><title>AFG-CodeLab</title><style>{CSS}</style><link rel="stylesheet" href="./assets/campus.css">'
            f'{frame}{switch}{body}{mobile}</main><script type="application/json" id="translations">{dictionary}</script><script src="./assets/language.js"></script>{bridge}</html>').encode()


# The hosting proxy can discard custom session cookies. Keep the opaque session
# in the current tab and send it in POST bodies, never in a link or query string.
CLOUD_SESSION = """<script data-mode="{mode}" data-ticket="{ticket}">
(async function () {{
    const key = 'codelab.session';
    const script = document.currentScript;
    const mode = script.dataset.mode;
    if (mode === 'clear') sessionStorage.removeItem(key);
    if (mode === 'login') {{
        sessionStorage.setItem(key, script.dataset.ticket);
        location.replace(new URL('./', document.baseURI));
        return;
    }}
    const ticket = sessionStorage.getItem(key);
    if (!ticket) return;
    if (mode === 'resume') {{
        const response = await fetch(location.pathname, {{
            method: 'POST',
            body: new URLSearchParams({{action:'resume', session:ticket}})
        }});
        if (response.ok) {{
            const markup = await response.text();
            document.open();
            document.write(markup);
            document.close();
            if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
        }} else if (response.status === 401) {{
            sessionStorage.removeItem(key);
        }}
        return;
    }}
    function hidden(form, name, value) {{
        const input = document.createElement('input');
        input.type = 'hidden'; input.name = name; input.value = value;
        form.append(input);
    }}
    for (const form of document.forms)
        if (form.method === 'post') hidden(form, 'session', ticket);
    for (const link of document.querySelectorAll('a[download],a[href="./records"],a[href="./export"],a[href="./tutor"]')) {{
        link.addEventListener('click', event => {{
            event.preventDefault();
            const form = document.createElement('form');
            form.method = 'post'; form.action = link.href;
            hidden(form, 'action', 'resume'); hidden(form, 'session', ticket);
            document.body.append(form); form.submit(); form.remove();
        }});
    }}
}})();
</script>"""


def feedback_text(value):
    if re.fullmatch(r"Синтаксисті тексер\. Жол (?:\d+|—)\.",value):
        return E(value)
    return f'<span data-verbatim>{E(value)}</span>'


def login_page(username="", error=False):
    alert = '<p class="notice error" role="alert">Проверь логин и пароль и попробуй ещё раз.</p>' if error else ''
    fields = (f'<label>Логин<input required name="username" value="{E(username)}" autocomplete="username" maxlength="20" autocapitalize="none" spellcheck="false"></label>'
              '<label>Пароль<input required type="password" name="password" autocomplete="current-password"></label>')
    return ('<article class="hero"><div><small>PYTHON · 3 МОДУЛЬ</small><h2>Программалау негіздері</h2><p>12 миссиядан тұратын оқу курсы</p></div></article>'
            '<div class="gate"><h2>Оқу станциясына кіру</h2><p>Введи логин и пароль, которые дал учитель.</p>'
            + alert + form("login", fields, "Кіру") + '</div>')


def student_page(conn, pid, csrf):
    s = conn.execute("SELECT * FROM student WHERE pid=?", (pid,)).fetchone()
    total = conn.execute("SELECT SUM(xp) FROM work WHERE pid=?", (pid,)).fetchone()[0]
    history = conn.execute("SELECT task,score,xp FROM work WHERE pid=? AND state='done' ORDER BY task", (pid,)).fetchall()
    summary = f'<p>{E(pid)} · Аяқталған тапсырмалар {len(history)} / 12 · {total} XP</p>'
    if history:
        last = history[-1]
        val = "өткізілді" if last["score"] is None else f'{last["score"]} / 2'
        summary += f'<p>Соңғы тапсырма №{last["task"]}. Дербес жұмыс — {val}. Ойын ұпайы +{last["xp"]} XP.</p>'
    i = s["current"]
    if i > len(TASKS):
        return "<h1>Курс аяқталды</h1>" + summary
    w = conn.execute("SELECT * FROM work WHERE pid=? AND task=?", (pid,i)).fetchone()
    t, mod = TASKS[i-1], MODULES[(i-1)//4]
    extras = {"task": i, "tries":w["tries"]}
    body = f'<h1>{E(t.title)}</h1>{summary}<small>{E(mod[0])} · {i} / 12 · {E(t.level)}</small>'
    if w["state"] in ("accepted","assisted"):
        body += f'<section id="submission-state" class="notice success"><strong>Кері байланыс</strong><p>{feedback_text(w["feedback"])}</p></section>'
        inputs = "".join(f'<label>{E(q)}<input required type="number" step="1" name="a{k}"></label>' for k,(q,_) in enumerate(t.probe))
        return body + '<h2>Дербес тексеру</h2><p>Екі жауапты көмексіз, бір рет жібер. Екеуі де бүтін сан.</p>' + form("probe",inputs,"Жауаптарды жіберу",csrf,extras) + '<p>Қатыса алмасаң, оқытушыға хабарла.</p>'
    body += f'<details><summary>Мақсат және теория</summary><p>{E(mod[1])}</p><p>{E(mod[2])}</p><p>{E(mod[3])}</p></details><section><h2>Тапсырма</h2><p>{E(t.prompt)}</p><pre>solve({E(repr(t.cases[0][0]))}) → {E(repr(t.cases[0][1]))}</pre><p>Дұрыс шешім үшін {XP[w["level"]]} XP. Ойын ұпайлары пән бағасына әсер етпейді.</p></section>'
    if w["state"] == "waiting":
        return body + ('<section id="submission-state" class="notice success" role="status"><h2>Решение отправлено</h2>'
                       '<p>Работа у учителя. Когда он её проверит, здесь появится ответ.</p>'
                       '<form method="get" action="./lesson#submission-state"><button>Проверить статус</button></form></section>'
                       f'<details><summary>Посмотреть отправленную работу</summary><pre>{E(w["code"])}</pre><p data-verbatim>{E(w["reflection"])}</p></details>')
    count = w["hints"]
    body += '<section class="hint-panel"><h2>Есепке арналған кеңестер</h2>'
    for n, hint in enumerate(t.hints[:count], 1):
        body += f'<div class="hint-item" id="hint-{n}"><strong>Подсказка {n} / 3</strong><p>{E(hint)}</p></div>'
    if count < 3:
        body += f'<button form="solution" formnovalidate name="action" value="hint">Келесі кеңесті ашу · {count+1} / 3</button>'
    body += '</section>' + tutor_panel(conn, pid, i, w["level"])
    hidden = ''.join(f'<input type="hidden" name="{k}" value="{E(v)}">' for k,v in dict(extras, csrf=csrf, number=count+1).items())
    body += '<section id="submission-state"><h2>Шешімді жіберу</h2>'
    if w["feedback"]:
        body += f'<div class="notice error" role="alert"><strong>Исправь решение и отправь снова</strong><p>{feedback_text(w["feedback"])}</p></div>'
    body += ('<p>Заполни оба поля. Учитель проверит код и оставит отзыв.</p>'
             f'<form id="solution" method="post" action="./">{hidden}'
             f'<label>Python шешімі<textarea required maxlength="6000" rows="8" name="code" aria-describedby="code-error">{E(w["code"])}</textarea></label>'
             '<p hidden class="field-error" id="code-error" role="alert">Сначала введи код на Python.</p>'
             f'<label>{E(t.reflect)}<textarea required maxlength="500" rows="2" name="reflection" aria-describedby="reflection-error">{E(w["reflection"])}</textarea></label>'
             '<p hidden class="field-error" id="reflection-error" role="alert">Напиши короткий ответ на вопрос выше.</p>'
             '<button name="action" value="submit">Тексеруге жіберу</button></form></section>')
    return body


def tutor_turns(conn, pid, task):
    return conn.execute("SELECT n,question,answer FROM tutor_turn WHERE pid=? AND task=? ORDER BY n", (pid, task)).fetchall()


def tutor_panel(conn, pid, task, level):
    """Shown only while the task is open: never during review or the independent probe."""
    if not tutor.enabled():
        return ''
    turns = tutor_turns(conn, pid, task)
    allowed = tutor.limit(level)
    body = f'<section class="tutor-panel"><h2>ИИ-тьютор</h2><p>Тьютор шешімді жазбайды. Деңгейің өскен сайын ол азырақ көмектеседі. Бұл тапсырмадағы сұрақ саны: {allowed}</p>'
    for t in turns:
        body += (f'<div class="hint-item" id="tutor-{t["n"]}"><strong>Сұрақ {t["n"]} / {allowed}</strong>'
                 f'<p data-verbatim>{E(t["question"])}</p><p data-verbatim>{E(t["answer"])}</p></div>')
    if len(turns) < allowed:
        body += (f'<label>Тьюторға сұрағың<textarea form="solution" maxlength="{tutor.QUESTION_LIMIT}" rows="2" name="question"></textarea></label>'
                 f'<button form="solution" formnovalidate name="action" value="tutor">Тьютордан сұрау · {len(turns)+1} / {allowed}</button>')
    else:
        body += '<p>Бұл тапсырмадағы сұрақтар таусылды. Кеңестерді қайта оқып, өзің байқап көр.</p>'
    return body + '</section>'


def ask_tutor(conn, pid, f):
    if not tutor.enabled():
        raise ValueError("Действие недоступно.")
    question = f.get("question", "").strip()
    if not question or len(question) > tutor.QUESTION_LIMIT:
        raise ValueError("Тьюторға сұрағыңды жаз (600 таңбаға дейін).")
    i = int(f["task"])
    def snapshot():
        s = conn.execute("SELECT current FROM student WHERE pid=?", (pid,)).fetchone()
        w = conn.execute("SELECT * FROM work WHERE pid=? AND task=?", (pid, i)).fetchone()
        if not s or s["current"] != i or not w or w["state"] != "open" or int(f["tries"]) != w["tries"]:
            raise ValueError("Состояние изменилось. Обновите страницу.")
        return w, tutor_turns(conn, pid, i)
    w, turns = snapshot()
    if len(turns) >= tutor.limit(w["level"]):
        raise ValueError("Бетті жаңарт / обновите страницу.")
    code, reflection = f.get("code", w["code"])[:6000], f.get("reflection", w["reflection"])[:500]
    # The network call runs outside the write lock so other learners are not blocked.
    answer = tutor.ask(TASKS[i-1], w["level"], code, reflection,
                       [(t["question"], t["answer"]) for t in turns], question)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        w, again = snapshot()
        if len(again) != len(turns):
            raise ValueError("Бетті жаңарт / обновите страницу.")
        n = len(turns) + 1
        conn.execute("INSERT INTO tutor_turn(pid,task,n,level,model,question,answer) VALUES(?,?,?,?,?,?,?)",
                     (pid, i, n, w["level"], tutor.MODEL, question, answer))
        conn.execute("UPDATE work SET code=?,reflection=? WHERE pid=? AND task=?", (code, reflection, pid, i))
        event(conn, pid, i, "tutor", n)
    return n


def teacher_page(conn, csrf, path):
    if path not in ("/","/teacher/review","/teacher/export"):
        return None
    waiting = conn.execute("SELECT count(*) FROM work WHERE state='waiting'").fetchone()[0]
    body = f'<h1>Кабинет преподавателя</h1><div class="teachnav"><a href="./">Учебная группа</a><a href="./teacher/review">Проверка работ ({waiting})</a><a href="./teacher/export">Выгрузки</a></div>'
    if path == "/teacher/export":
        return body + '<section><h2>Данные исследования</h2><p>В выборку входят участники с действующим согласием.</p><a class="cta" href="./export">События · CSV</a> <a class="cta" href="./records">Результаты задач · CSV</a> <a class="cta" href="./tutor">Диалоги с ИИ-тьютором · CSV</a></section>'
    rows = conn.execute("SELECT s.pid,s.arm,s.current,s.level,sum(w.xp) xp,sum(w.hints) hints FROM student s JOIN work w USING(pid) GROUP BY s.pid ORDER BY s.pid").fetchall()
    roster = '<div class="scroll"><table><tr><th>Код</th><th>Режим</th><th>Задание</th><th>Уровень</th><th>XP</th><th>Подсказки</th></tr>'
    for row in rows:
        roster += "<tr>"+"".join(f"<td>{E(v)}</td>" for v in row)+"</tr>"
    if path == '/':
        fields = ('<label>Логин<input required name="pid" minlength="3" maxlength="20" autocapitalize="characters"></label>'
                  '<p>От 3 до 20 латинских букв, цифр, дефисов или подчёркиваний. Первый символ — буква.</p>'
                  '<label>Режим <select name="arm"><option value="static">Постоянная награда</option>'
                  '<option value="afg">Адаптивная награда</option></select></label>')
        return (body + '<section><h2>Учебная группа</h2>' + roster + '</table></div></section>'
                '<details><summary>Добавить ученика</summary><p>Учебный аккаунт без участия в исследовании.</p>'
                + form("enroll", fields, "Создать логин и пароль", csrf) + '</details>')
    body += '<h2>Работы на проверку</h2>'
    if not waiting:
        body += '<p>Очередь пуста. Здесь появятся отправленные решения.</p>'
    for w in conn.execute("SELECT * FROM work WHERE state='waiting' ORDER BY task,pid"):
        t = TASKS[w["task"]-1]
        extras = {"pid":w["pid"],"task":w["task"],"tries":w["tries"]}
        body += f'<section><h3>{E(w["pid"])} · {E(t.title)}</h3><p>{E(t.prompt)}</p><pre>{E(w["code"])}</pre><p><span data-verbatim>{E(w["reflection"])}</span></p><p>На учебном компьютере проверьте все пары и требование к конструкции.</p><pre>'
        body += E("\n".join(f"solve({x!r}) → {y!r}" for x,y in t.cases)) + '</pre>'
        turns = tutor_turns(conn, w["pid"], w["task"])
        if turns:
            body += f'<details><summary>Диалог с ИИ-тьютором ({len(turns)})</summary>' + "".join(
                f'<p><b>{x["n"]}.</b> <span data-verbatim>{E(x["question"])}</span></p><p data-verbatim>{E(x["answer"])}</p>' for x in turns) + '</details>'
        fields = '<label>Краткая обратная связь<input name="feedback" maxlength="240" required></label><label>Решение <select name="verdict"><option value="retry">Вернуть на доработку</option><option value="accepted">Все тесты пройдены</option><option value="assisted">Завершить после разбора, 0 XP</option></select></label>'
        body += form("review",fields,"Сохранить",csrf,extras) + '</section>'
    for w in conn.execute("SELECT pid,task,tries FROM work WHERE state IN ('accepted','assisted')"):
        body += '<details><summary>Пропуск независимой пробы · '+E(w["pid"])+'</summary>' + form("missing",'<label>Причина <select name="why"><option value="absent">absent</option><option value="technical">technical</option><option value="assisted_probe">assisted_probe</option></select></label>',"Зафиксировать пропуск",csrf,dict(w))+'</details>'
    for w in conn.execute("SELECT pid,task,tries FROM work WHERE state='open' ORDER BY pid"):
        body += '<details><summary>Неявка на занятие · '+E(w["pid"])+' · №'+str(w["task"])+'</summary><p>Заполнять после закрытия окна досдачи.</p>'+form("absent","","Зафиксировать неявку и открыть следующую работу",csrf,dict(w))+'</details>'
    return body


def mutate(conn, actor, f):
    action = f["action"]
    teacher = actor == "ADMIN"
    if teacher != (action in ("review","missing","absent")):
        raise ValueError("Действие недоступно.")
    pid = f["pid"] if teacher else actor
    s = conn.execute("SELECT * FROM student WHERE pid=?", (pid,)).fetchone()
    i = int(f["task"])
    if not s or s["current"] != i or not 1 <= i <= len(TASKS):
        raise ValueError("Состояние изменилось. Обновите страницу.")
    w = conn.execute("SELECT * FROM work WHERE pid=? AND task=?", (pid,i)).fetchone()
    if int(f["tries"]) != w["tries"]:
        raise ValueError("Откройте актуальную версию работы.")
    t = TASKS[i-1]
    def update(query, *values):
        conn.execute("UPDATE work SET "+query+" WHERE pid=? AND task=?", (*values,pid,i))
    if action == "hint" and w["state"] == "open" and int(f["number"]) == w["hints"]+1 <= 3:
        update("hints=hints+1,code=?,reflection=?",f.get("code",w["code"])[:6000],f.get("reflection",w["reflection"])[:500])
        event(conn,pid,i,"hint",w["hints"]+1)
    elif action == "submit" and w["state"] == "open":
        code,reflection = f["code"].strip(),f["reflection"].strip()
        if not code or len(code)>6000 or not reflection or len(reflection)>500:
            raise ValueError("Проверьте длину кода и рефлексии.")
        try:
            ast.parse(code)
            state, feedback = "waiting",""
        except (SyntaxError, ValueError, RecursionError) as exc:
            state, feedback = "open", f"Синтаксисті тексер. Жол {getattr(exc,'lineno',None) or '—'}."
        update("code=?,reflection=?,tries=tries+1,state=?,feedback=?",code,reflection,state,feedback)
        event(conn,pid,i,"submit",state)
    elif action == "review" and w["state"] == "waiting":
        verdict = f["verdict"]
        if verdict not in ("retry","assisted","accepted") or not f["feedback"].strip():
            raise ValueError("Укажите решение и обратную связь.")
        points = XP[w["level"]] if verdict == "accepted" else 0
        update("state=?,feedback=?,xp=?", "open" if verdict=="retry" else verdict,f["feedback"][:240],points)
        event(conn,pid,i,"review",verdict)
        if verdict != "retry":
            event(conn,pid,i,"reward",points)
    elif (action in ("probe","missing") and w["state"] in ("accepted","assisted")) or (action == "absent" and w["state"] == "open"):
        if action in ("missing","absent"):
            why = "absent" if action == "absent" else f["why"]
            if why not in ("absent","technical","assisted_probe"):
                raise ValueError("Укажите причину пропуска.")
            event(conn,pid,i,"missing",why)
            score = None
        else:
            score = sum(int(f[f"a{k}"]) == correct for k,(_,correct) in enumerate(t.probe))
            event(conn,pid,i,"probe",score)
        prior = [r[0] for r in conn.execute("SELECT score FROM work WHERE pid=? AND score IS NOT NULL ORDER BY task",(pid,))]
        level,streak,m,reason = decide(s["arm"],s["level"],s["streak"],prior,score)
        update("state='done',score=?,mastery=?,next_level=?,reason=?",score,float(m) if m is not None else None,level,reason)
        conn.execute("UPDATE student SET current=?,level=?,streak=? WHERE pid=?",(i+1,level,streak,pid))
        if i < len(TASKS):
            conn.execute("INSERT INTO work(pid,task,level) VALUES(?,?,?)",(pid,i+1,level))
        event(conn,pid,i,"decision",reason)
    else:
        raise ValueError("Бетті жаңарт / обновите страницу.")


def export(conn, path):
    if path == "/tutor":
        query = """SELECT t.pid,s.arm,t.task,t.n,t.level,t.utc,t.model,t.question,t.answer
                   FROM tutor_turn t JOIN student s USING(pid) WHERE s.research=1 ORDER BY t.pid,t.task,t.n"""
    elif path == "/export":
        query = "SELECT e.id,e.utc,e.pid,s.arm,e.task,e.kind,e.value,e.version FROM event e JOIN student s USING(pid) WHERE s.research=1 ORDER BY e.id"
    else:
        query = """SELECT s.pid,s.arm,w.task,w.level,w.hints,w.tries,w.state,w.score,w.mastery,
                   w.next_level,w.reason,w.xp,
                   (SELECT count(*) FROM tutor_turn t WHERE t.pid=w.pid AND t.task=w.task) AS tutor
                   FROM student s JOIN work w USING(pid)
                   WHERE s.research=1 ORDER BY s.pid,w.task"""
    data = conn.execute(query)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([item[0] for item in data.description])
    writer.writerows(data)
    return out.getvalue().encode("utf-8-sig")


def application(env, respond):
    path = env.get("PATH_INFO","/") or "/"
    mounted = bool(env.get("SCRIPT_NAME", "").rstrip("/"))
    def render(*args, mode="attach", ticket=""):
        # Relative URLs retain the public proxy prefix, including on nested pages.
        base = "../" * (path.count("/") - 1) or "./"
        bridge = CLOUD_SESSION.format(mode=mode, ticket=E(ticket)) if mounted else ""
        return shell(*args, base=base, bridge=bridge)
    headers = [("X-Frame-Options","DENY"),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Referrer-Policy","no-referrer")]
    def send(status, body=b"", mime="text/html; charset=utf-8"):
        respond(status, headers+[("Content-Type",mime)])
        return [body]
    cookie = SimpleCookie()
    cookie.load(env.get("HTTP_COOKIE",""))
    sid = cookie["afg"].value if "afg" in cookie else ""
    with closing(dbconnect()) as conn:
        try:
            posting = env["REQUEST_METHOD"] == "POST"
            if posting:
                size = int(env.get("CONTENT_LENGTH") or 0)
                if not 0 < size <= 90000:
                    raise ValueError("Недопустимый размер формы.")
                f = {k:v[0] for k,v in parse_qs(env["wsgi.input"].read(size).decode(), keep_blank_values=True, max_num_fields=12).items()}
                if mounted and f.get("session"):
                    sid = f["session"]
            actor,csrf,expires = SESSIONS.get(sid,("","",0))
            if expires < time.time():
                actor = ""
                SESSIONS.pop(sid,None)
            resuming = mounted and posting and f.get("action") == "resume"
            if resuming and not actor:
                return send("401 Unauthorized", render(login_page(), mode="clear"))
            if posting and not resuming and path == "/":
                if f["action"] == "login":
                    username = f.get("username", "")
                    actor = authenticate(conn, username, f.get("password", ""))
                    if not actor:
                        return send("401 Unauthorized", render(login_page(username, error=True)))
                    SESSIONS.pop(sid,None)
                    sid = secrets.token_urlsafe(32)
                    SESSIONS[sid] = (actor,secrets.token_urlsafe(20),time.time()+4*3600)
                    headers.append(("Set-Cookie",f"afg={sid}; Path=/; HttpOnly; SameSite=Strict"))
                    if mounted:
                        return send("200 OK", render("", mode="login", ticket=sid))
                else:
                    if not actor or not secrets.compare_digest(f.get("csrf","").encode(),csrf.encode()):
                        raise ValueError("Қайта кіріңіз.")
                    if f["action"] == "logout":
                        SESSIONS.pop(sid,None)
                        headers.append(("Set-Cookie","afg=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"))
                        if mounted:
                            return send("200 OK", render(login_page(), mode="clear"))
                    elif f["action"] == "enroll" and actor == "ADMIN":
                        pid = f["pid"].strip().upper()
                        if f["arm"] not in ("static", "afg"):
                            raise ValueError("Действие недоступно.")
                        try:
                            with conn:
                                password = enroll(conn, pid, f["arm"], False)
                        except sqlite3.IntegrityError:
                            raise ValueError("Этот логин уже занят.")
                        details = (f'<section><h1>Аккаунт создан</h1><p>Передайте ученику эти данные. Пароль показан один раз.</p>'
                                   f'<p>Логин <code>{E(pid)}</code></p><p>Пароль <code>{E(password)}</code></p>'
                                   '<a href="./">Учебная группа</a></section>')
                        return send("201 Created", render(details, csrf))
                    elif f["action"] == "tutor" and actor != "ADMIN":
                        f["number"] = ask_tutor(conn,actor,f)
                    else:
                        with conn:
                            conn.execute("BEGIN IMMEDIATE")
                            mutate(conn,actor,f)
                target = '/lesson' if f['action'] in ('hint','submit','probe','tutor') else '/'
                if f["action"] == "tutor":
                    target += f'#tutor-{f["number"]}'
                if f["action"] == "hint":
                    target += f'#hint-{int(f["number"])}'
                if f["action"] == "submit":
                    target += '#submission-state'
                if f["action"] in ("review","missing","absent"):
                    target = "/teacher/review"
                headers.append(('Location', "." + target if mounted else target))
                return send("303 See Other")
            if env["REQUEST_METHOD"] != "GET" and not resuming:
                return send("405 Method Not Allowed")
            if path in ("/export","/records","/tutor"):
                if actor != "ADMIN":
                    return send("403 Forbidden")
                headers.append(("Content-Disposition",f'attachment; filename="{path[1:]}.csv"'))
                return send("200 OK",export(conn,path),"text/csv; charset=utf-8")
            if path in {"/assets/campus.css", "/assets/language.js", *(f"/assets/world{i}.png" for i in range(4))}:
                file = ROOT / path[1:]
                mime = {".css":"text/css", ".js":"text/javascript", ".png":"image/png"}[file.suffix]
                return send("200 OK",file.read_bytes(),mime)
            if path not in ("/","/lesson","/library","/course","/achievements","/teacher/review","/teacher/export") and not re.fullmatch(r"/lesson/(?:[1-9]|1[0-2])",path):
                return send("404 Not Found")
            if not actor:
                body = login_page()
            else:
                body = teacher_page(conn,csrf,path) if actor == "ADMIN" else campus.page(conn,actor,path,lambda: student_page(conn,actor,csrf))
                if body is None:
                    return send("404 Not Found",render('<h1>Миссия әзірге қолжетімсіз</h1><a href="./course">Курс картасы</a>'))
            return send("200 OK",render(body,csrf if actor else "",actor if actor != "ADMIN" else "",path,
                                        mode="attach" if actor else "resume"))
        except (ValueError, KeyError, OverflowError) as exc:
            return send("400 Bad Request",render(f'<p>{E(exc)}</p><a href="./">Қайту / Вернуться</a>'))


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="Локальный учебный сервер AFG-CodeLab")
    sub = parser.add_subparsers(dest="action",required=True)
    add = sub.add_parser("enroll")
    add.add_argument("pid")
    add.add_argument("arm",choices=["static","afg"])
    add.add_argument("--research",action="store_true",help="Получено согласие на исследование")
    sub.add_parser("serve").add_argument("--port",type=int,default=8765)
    sub.add_parser("reset-admin", help="Выдать новый пароль преподавателя")
    withdraw = sub.add_parser("withdraw",help="Исключить код из исследовательских выгрузок")
    withdraw.add_argument("pid")
    with closing(dbconnect()) as conn:
        conn.executescript(SCHEMA)
        args = parser.parse_args()
        if args.action == "enroll":
            with conn:
                password = enroll(conn,args.pid,args.arm,args.research)
            print(f"Логин: {args.pid}\nПароль: {password}")
            return
        if args.action == "withdraw":
            with conn:
                if not conn.execute("UPDATE student SET research=0 WHERE pid=?",(args.pid,)).rowcount:
                    parser.error("Код не найден")
            return
        password = setup_teacher(conn, reset=args.action == "reset-admin")
        if password:
            print(f"Логин преподавателя: ADMIN  |  Пароль: {password}", flush=True)
        if args.action == "reset-admin":
            return
    with make_server("127.0.0.1", args.port, application, handler_class=QuietHandler) as srv:
        print(f"http://127.0.0.1:{args.port}",flush=True)
        srv.serve_forever()


if __name__ == "__main__":
    os.umask(0o077)
    main()
