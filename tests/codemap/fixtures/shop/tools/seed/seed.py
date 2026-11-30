"""Seed the fake shop database."""
from .db import connect, Seeder


def main():
    connect("x")
    Seeder().run()


if __name__ == "__main__":
    main()
