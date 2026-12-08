"""Run this only on the learner's computer with the learner's own source file."""
import argparse
import ast
import runpy

def main():
    p = argparse.ArgumentParser(description="Проверка собственной функции solve на одном примере")
    p.add_argument("file")
    p.add_argument("argument",help="Аргумент solve как литерал Python")
    p.add_argument("expected",help="Ожидаемый результат как литерал Python")
    args = p.parse_args()
    value = ast.literal_eval(args.argument)
    expected = ast.literal_eval(args.expected)
    actual = runpy.run_path(args.file)["solve"](value)
    good = type(actual) is type(expected) and actual == expected
    print(f"Ввод {value!r} · ожидалось {expected!r} · получено {actual!r}")
    raise SystemExit(0 if good else 1)

if __name__ == "__main__":
    main()

