"""Student campus: course navigation, personal history and module library."""
from html import escape
from content import MODULES, TASKS

NAMES = ("Алгоритмдер", "Циклдер мен массивтер", "Функциялар мен құрылымдар")
NAV = (("/", "⌂", "Басты бет"), ("/course", "▦", "Курс картасы"), ("/library", "▤", "Кітапхана"), ("/achievements", "☆", "Жетістіктер"))
CHALLENGES = (("23 дәптерді 5-тен буғанда неше толық бума шығады?", 4, "23 // 5 = 4. Үш дәптер артылып қалады."),
              ("[3, 0, −1, 5] тізіміндегі оң сандардың қосындысы қандай?", 8, "Оң мәндер 3 және 5. Қосындысы 8."),
              ("{'a': 1, 'b': 4} сөздігінде неше кілт бар?", 2, "Кілттер — 'a' және 'b'. Сондықтан len нәтижесі 2."))


def navigation(path, logout, pid):
    links = ''.join(f'<a href=".{url}" class="{"active" if url==path or (url=="/course" and path.startswith("/lesson")) else ""}"><i>{icon}</i>{name}</a>' for url,icon,name in NAV)
    return f'<aside><a href="./" class="brand"><b>⌁</b> CodeLab</a><nav>{links}</nav><div class="account"><strong>{escape(pid)}</strong><small>Оқушы кабинеті</small>{logout}</div></aside>'


def card(module, current, completed):
    first=module*4+1
    count=sum(first<=i<first+4 for i in completed)
    status="Аяқталды" if count==4 else "Өтуде" if first<=current<first+4 else "Модуль"
    return f'<a class="world" href="./course#module-{module+1}"><div class="art art{module+1}"><span>{status}</span></div><div class="cardbody"><small>МОДУЛЬ 0{module+1}</small><h3>{NAMES[module]}</h3><div class="meter"><b style="width:{25*count}%"></b></div><footer><span>{count} / 4 миссия</span><strong>↗</strong></footer></div></a>'


def prizes(accepted):
    criteria=[("✧","Алғашқы шешім","Бір тапсырманы сәтті тапсыр.",bool(accepted))]
    for k,label in enumerate(("Алгоритм шебері","Цикл зерттеушісі","Функция сәулетшісі")):
        criteria.append((("◇","⟳","⬡")[k],label,f'{k+1}-модульдегі төрт шешімді сәтті тапсыр.',all(i in accepted for i in range(4*k+1,4*k+5))))
    return criteria


def page(conn,pid,path,lesson):
    student=conn.execute("SELECT current FROM student WHERE pid=?",(pid,)).fetchone()
    current=student[0]
    rows={r["task"]:r for r in conn.execute("SELECT * FROM work WHERE pid=?",(pid,))}
    done={i for i,r in rows.items() if r["state"]=="done" and r["tries"]>0}
    accepted={i for i,r in rows.items() if r["xp"]>0}
    xp=sum(r["xp"] for r in rows.values())
    awards=prizes(accepted)
    cards='<div class="worlds">'+''.join(card(k,current,done) for k in range(3))+'</div>'
    if path=="/":
        mission=f'<h2>{escape(TASKS[current-1].title)}</h2><p>{escape(MODULES[(current-1)//4][0])}</p><a class="cta" href="./lesson">Миссияны бастау <b>→</b></a>' if current<=12 else '<h2>Курс аяқталды</h2><a class="cta" href="./achievements">Жетістіктерімді көру →</a>'
        return (f'<div class="topline"><span>CodeLab &nbsp; / &nbsp; Оқу кеңістігі</span><b class="points">✦ {xp} XP</b></div><h1>Оқу станциясы</h1>'
                f'<article class="hero"><div><small>◈ &nbsp; {"АҒЫМДАҒЫ МИССИЯ" if current<=12 else "КУРС ҚОРЫТЫНДЫСЫ"}</small>{mission}</div></article>'
                f'<div class="metrics"><div><i>⚑</i><span>Миссиялар<strong>{len(done)} / 12</strong></span></div><div><i>✦</i><span>Жиналған ұпай<strong>{xp} XP</strong></span></div><div><i>☆</i><span>Жетістіктер<strong>{sum(v[3] for v in awards)} / 4</strong></span></div></div>'
                f'<div class="heading"><h2>Менің модульдерім</h2><a href="./course">Курс картасы →</a></div>{cards}')
    if path=="/lesson":
        return '<a href="./course">← Курс картасы</a>'+lesson()
    if path=="/course":
        blocks=[]
        for k,name in enumerate(NAMES):
            items=[]
            for i in range(4*k+1,4*k+5):
                title=escape(TASKS[i-1].title)
                if i==current: label=f'<a class="cta" href="./lesson">Жалғастыру →</a>'
                elif i<current: label=f'<a href="./lesson/{i}">Жұмысты көру →</a>'
                else: label='<small>Кезекте</small>'
                items.append(f'<li><code>{i:02}</code><strong>{title}</strong>{label}</li>')
            blocks.append(f'<section id="module-{k+1}"><small>МОДУЛЬ 0{k+1}</small><h2>{name}</h2><ul>{"".join(items)}</ul></section>')
        return '<h1>Курс картасы</h1>'+''.join(blocks)
    if path.startswith("/lesson/"):
        idx=int(path.split("/")[-1])
        if idx==current and idx<=12:return lesson()
        if idx not in rows or idx>=current:return None
        r=rows[idx];t=TASKS[idx-1]
        return f'<a href="./course">← Курс картасы</a><h1>{escape(t.title)}</h1><section><h2>Миссия қорытындысы</h2><p>{escape(t.prompt)}</p><b>✦ {r["xp"]} XP</b><h3>Менің шешімім</h3><pre>{escape(r["code"]) or "Шешім тапсырылмады."}</pre><h3>Рефлексия</h3><p data-verbatim>{escape(r["reflection"]) or "—"}</p><h3>Кері байланыс</h3><p data-verbatim>{escape(r["feedback"]) or "—"}</p></section>'
    if path=="/achievements":
        tiles=''.join(f'<section class="prize {"won" if earned else ""}"><i>{icon}</i><small>{"АЛЫНДЫ" if earned else "АШЫЛМАҒАН"}</small><h2>{name}</h2><p>{rule}</p></section>' for icon,name,rule,earned in awards)
        return f'<h1>Жетістіктерім</h1><p>Ашылған белгілер · {sum(x[3] for x in awards)} / 4</p><div class="prizes">{tiles}</div>'
    if path=="/library":
        blocks=[]
        for k,mod in enumerate(MODULES):
            q,answer,feedback=CHALLENGES[k]
            blocks.append(f'<section><small>МОДУЛЬ 0{k+1}</small><h2>{escape(mod[0])}</h2><p>{escape(mod[1])}</p><details><summary>Конспектіні оқу</summary><p>{escape(mod[2])}</p><p>{escape(mod[3])}</p></details><form class="practice" data-answer="{answer}" data-feedback="{escape(feedback)}"><label>{q}<input type="number" required step="1"></label><button>Өзімді тексеру</button><output aria-live="polite"></output></form></section>')
        return '<h1>Кітапхана</h1>'+''.join(blocks)+"""<script>for(const f of document.querySelectorAll('.practice'))f.onsubmit=e=>{e.preventDefault();window.afgPracticeMessage(f.querySelector('output'),Number(f.querySelector('input').value)===Number(f.dataset.answer)?'Дұрыс! '+f.dataset.feedback:'Қайта ойланып көр. Конспект саған көмектеседі.')}</script>"""
    return None
