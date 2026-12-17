from django.core.management.base import BaseCommand
from game.models import Achievement, SiteTemplate

ACHIEVEMENTS = [
    ('first_site', 'Первый сайт', 'Создайте свой первый сайт', '🌐', 10, 50),
    ('five_sites', 'Строитель', 'Имейте 5 сайтов одновременно', '🏗️', 50, 500),
    ('first_design', 'Дизайнер-новичок', 'Создайте первый дизайн', '🎨', 10, 50),
    ('ten_designs', 'Дизайн-студия', 'Создайте 10 дизайнов', '🖌️', 100, 1000),
    ('rich', 'Богач', 'Накопите 10 000 монет', '💰', 100, 0),
    ('influencer', 'Инфлюенсер', 'Суммарный трафик 500', '📢', 50, 300),
    ('famous', 'Знаменитость', 'Суммарный трафик 5000', '🌟', 200, 2000),
    ('popular', 'Популярный', 'Репутация 50+', '⭐', 100, 500),
    ('alliance_member', 'В альянсе', 'Вступите в альянс', '🤝', 30, 100),
    ('war_veteran', 'Ветеран войн', 'Объявите войну', '⚔️', 50, 200),
    ('hacker_pro', 'Хакер-профи', '5 успешных взломов', '🕶️', 150, 500),
    ('lawyer_pro', 'Адвокат', 'Выиграйте 3 дела', '⚖️', 150, 500),
    ('subscriber', 'Подписчик', 'Активируйте подписку', '💎', 50, 0),
]

TEMPLATES = [
    {'name': 'Кофейня', 'category': 'shop', 'description': 'Уютный шаблон для кофейни',
     'bg_color': '#fef9e7',
     'blocks': [
         {'type': 'heading_huge', 'content': '<h1 style="text-align:center;">☕ Кофейня</h1>'},
         {'type': 'text_normal', 'content': '<p style="text-align:center;">Лучший кофе в городе</p>'},
         {'type': 'divider_solid', 'content': '<hr>'},
         {'type': 'heading_center', 'content': '<h2>Меню</h2>'},
     ]},
    {'name': 'IT-стартап', 'category': 'tech', 'description': 'Современный шаблон для стартапа',
     'bg_color': '#ffffff',
     'blocks': [
         {'type': 'heading_huge', 'content': '<h1>🚀 Наш стартап</h1>'},
         {'type': 'text_normal', 'content': '<p>Мы делаем будущее</p>'},
         {'type': 'btn_primary', 'content': '<a href="#">Узнать больше</a>'},
     ]},
]

class Command(BaseCommand):
    help = 'Создать стартовые достижения и шаблоны'

    def handle(self, *args, **options):
        created_ach = 0
        for key, name, desc, icon, xp, coins in ACHIEVEMENTS:
            obj, created = Achievement.objects.get_or_create(
                key=key, defaults={'name': name, 'description': desc, 'icon': icon,
                                   'xp_reward': xp, 'coins_reward': coins})
            if created: created_ach += 1
        created_tpl = 0
        for t in TEMPLATES:
            obj, created = SiteTemplate.objects.get_or_create(
                name=t['name'], defaults={'category': t['category'], 'description': t['description'],
                                          'bg_color': t['bg_color'], 'blocks': t['blocks']})
            if created: created_tpl += 1
        self.stdout.write(self.style.SUCCESS(f'Created {created_ach} achievements, {created_tpl} templates'))