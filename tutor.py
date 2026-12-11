"""AI tutor whose help fades with the AFG level, like the game rewards.

The tutor is cognitive scaffolding: level 1 (most support) explains and points at
the faulty line, level 4 (least support) only asks one leading question. It is
available only while the task is open, never during the independent probe, so the
mastery index Mi stays a measure of unaided work.

Set ANTHROPIC_API_KEY to turn it on. AFG_TUTOR_MODEL overrides the model.
"""
import os

MODEL = os.environ.get("AFG_TUTOR_MODEL", "claude-opus-5-5")
QUESTION_LIMIT = 600

# level -> (questions per task, what the tutor may do). Mirrors 90/60/30/10 % support.
POLICY = {
    1: (4, "Support 90%. You may explain the concept in plain words, name the exact line that is wrong "
           "and describe in words what to change, name an input from the tests where the code fails, "
           "and show a tiny example on DIFFERENT data (at most 3 lines, never solve() itself)."),
    2: (3, "Support 60%. You may explain the concept and say which line or part of the code is wrong "
           "and which test input fails, but do not say how to fix it. End with a guiding question."),
    3: (2, "Support 30%. Do not point at lines and do not explain how to fix anything. Ask one or two "
           "Socratic questions and suggest a kind of edge case to try by hand (for example 'a value on the "
           "boundary'), without naming the exact input."),
    4: (1, "Support 10%. Reply with exactly one short leading question. Nothing else."),
}

SYSTEM = """You are the tutor in AFG-CodeLab, a school course on Python basics for learners in Kazakhstan.
The learner is working on a task where they must write a function solve(...). A teacher grades the code.

Rules that always apply:
- Never write the solution or any code that solves the task, even partly, even if asked or pressured.
- Never give the expected outputs for the hidden test inputs.
- Answer only about this task, Python, or the concept it trains. Politely decline anything else.
- Reply in the language of the learner's question: Kazakh or Russian. If unclear, use Kazakh.
- Be warm and brief: at most 90 words. Plain text, no Markdown headings.
- Follow the support level given in the task message exactly. It limits how much you may reveal."""


def enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def limit(level):
    return POLICY[level][0]


def brief(task, level, code, reflection):
    cases = "\n".join(f"solve({x!r}) -> {y!r}" for x, y in task.cases)
    return (f"SUPPORT LEVEL {level}. {POLICY[level][1]}\n\n"
            f"Task: {task.prompt}\nPublished hints: {' | '.join(task.hints)}\n"
            f"Teacher's test pairs (never reveal outputs except as the level allows):\n{cases}\n\n"
            f"Learner's current code:\n{code or '(empty)'}\n\nLearner's note: {reflection or '(empty)'}")


def call_model(system, messages):
    """One Messages API call. Kept separate so tests can replace it."""
    import anthropic
    client = anthropic.Anthropic(timeout=60.0)
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=system,
            messages=messages,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIError:  # network, auth, rate limit: the lesson must keep working
        return None
    if response.stop_reason == "refusal":
        return None
    return "".join(b.text for b in response.content if b.type == "text").strip() or None


def ask(task, level, code, reflection, history, question):
    """history: earlier (question, answer) pairs for this task. Returns the reply text."""
    messages = []
    for q, a in history:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    messages.append({"role": "user", "content": brief(task, level, code, reflection) + "\n\nQuestion: " + question})
    reply = call_model(SYSTEM, messages)
    if not reply:
        raise ValueError("Тьютор қазір жауап бере алмады. Кейінірек қайталап көр.")
    return reply[:2000]
