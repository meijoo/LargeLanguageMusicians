"""Import/CLI bridge for the independent Composer C folder."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parent / 'Composer C')]

if __name__ == '__main__':
    from composer_c.composer import main
    raise SystemExit(main())
