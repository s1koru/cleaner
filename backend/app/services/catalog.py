import json

from sqlalchemy import text

DAILY = ('dishes', 'trash', 'tidy', 'table')
CATALOG = [
    ('dishes', 'kitchen', 'Освободить раковину и загрузить посудомойку', 5, 'daily',
     ['Собрать посуду со стола', 'Загрузить посудомойку', 'Освободить раковину'], None),
    ('trash', 'kitchen', 'Проверить мусор', 3, 'daily',
     ['Проверить, полон ли пакет', 'Вынести полный пакет и вставить новый'], None),
    ('tidy', 'room', 'Вернуть порядок в комнате', 5, 'daily',
     ['Освободить диван', 'Собрать мусор', 'Заправить кровать'], None),
    ('table', 'kitchen', 'Прибрать стол и столешницу', 3, 'daily',
     ['Освободить стол и столешницу', 'Протереть стол', 'Протереть столешницу'], None),
    ('stove', 'kitchen', 'Протереть плиту', 4, 'stove', ['Протереть плиту'], None),
    ('kitchen-shelf', 'kitchen', 'Протереть полку над холодильником', 4, 'weekly',
     ['Снять вещи с полки', 'Протереть полку', 'Вернуть вещи на место'], None),
    ('kitchen-dry-food', 'kitchen', 'Прибрать специи и крупы', 5, 'weekly',
     ['Разобрать специи и крупы', 'Убрать просыпавшееся и протереть место хранения'], None),
    ('kitchen-cabinets', 'kitchen', 'Протереть шкафы изнутри', 6, 'weekly',
     ['Освободить поверхности внутри шкафов', 'Протереть поверхности', 'Вернуть вещи на место'], None),
    ('fridge', 'kitchen', 'Ревизия холодильника', 10, 'fortnight',
     ['Проверить продукты', 'Убрать просроченное', 'Протереть полки и ящики'], None),
    ('kitchen-floor', 'kitchen', 'Пропылесосить и вымыть пол', 9, 'weekly',
     ['Пропылесосить пол на кухне', 'Вымыть пол на кухне'], None),
    ('kitchen-sill', 'kitchen', 'Протереть подоконники', 3, 'weekly', ['Протереть подоконники на кухне'], None),
    ('hall-floor', 'hallway', 'Пропылесосить и вымыть пол', 7, 'weekly',
     ['Пропылесосить пол в коридоре', 'Вымыть пол в коридоре'], None),
    ('hall-rug', 'hallway', 'Почистить коврик', 3, 'weekly', ['Убрать с коврика крошки и волосы'], None),
    ('hall-shoes', 'hallway', 'Расставить обувь', 2, 'weekly', ['Собрать обувь по парам и поставить на место'], None),
    ('toilet', 'bathroom', 'Вымыть унитаз', 6, 'weekly', ['Вымыть унитаз'], None),
    ('sink', 'bathroom', 'Протереть раковину', 3, 'weekly', ['Протереть раковину и кран'], None),
    ('mirror', 'bathroom', 'Протереть зеркало', 2, 'weekly', ['Протереть зеркало'], None),
    ('drain', 'bathroom', 'Убрать волосы из слива', 3, 'weekly', ['Убрать волосы из слива'], None),
    ('bath-floor', 'bathroom', 'Пропылесосить и вымыть пол', 7, 'weekly',
     ['Пропылесосить сухой пол в ванной', 'Вымыть пол в ванной'], None),
    ('bath-shower', 'bathroom', 'Вымыть душевую', 8, 'weekly', ['Вымыть поддон', 'Очистить стекла душевой'], None),
    ('bath-trash', 'bathroom', 'Вынести мусор из ванной', 3, 'weekly', ['Вынести пакет и вставить новый'], None),
    ('laundry', 'bathroom', 'Постирать и высушить вещи', 6, 'weekly',
     ['Загрузить вещи', 'Запустить стирку', 'Переложить вещи на сушку'], None),
    ('room-floor', 'room', 'Пропылесосить и вымыть пол', 12, 'weekly',
     ['Пропылесосить пол в комнате', 'Вымыть пол в комнате'], None),
    ('room-sill', 'room', 'Протереть подоконники', 3, 'weekly', ['Протереть подоконники в комнате'], None),
    ('dust', 'room', 'Убрать пыль под телевизором и на журнальном столике', 4, 'weekly',
     ['Протереть пыль под телевизором', 'Протереть журнальный столик'], None),
    ('pantry', 'pantry', 'Разобрать одну полку', 12, 'extra',
     ['Выбрать полку', 'Рассортировать вещи', 'Вернуть нужное на место'], None),
]


def seed_templates(conn, update=False):
    existing = """DO UPDATE SET title=excluded.title, minutes=excluded.minutes, cadence=excluded.cadence,
        steps=excluded.steps, prerequisite=excluded.prerequisite""" if update else 'DO NOTHING'
    conn.execute(text("""INSERT INTO task_template(code, zone_id, title, minutes, cadence, steps, prerequisite)
        SELECT :code, id, :title, :minutes, :cadence, :steps, :prerequisite FROM zone WHERE code=:zone
        ON CONFLICT(code) """ + existing), [
        dict(code=code, zone=zone, title=title, minutes=minutes, cadence=cadence,
             steps=json.dumps(steps, ensure_ascii=False), prerequisite=prerequisite)
        for code, zone, title, minutes, cadence, steps, prerequisite in CATALOG
    ])

