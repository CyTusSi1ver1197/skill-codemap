"""Fake database helpers for seeding the shop fixture."""


def connect(url):
    return {"url": url}


class Seeder:
    def run(self):
        self.insert()

    def insert(self):
        return None
