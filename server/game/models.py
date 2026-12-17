from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta


SUBSCRIPTION_LIMITS = {
    'free':  {'max_sites': 1,  'max_designs': 3,  'bot_mult': 1.0},
    'basic': {'max_sites': 3,  'max_designs': 10, 'bot_mult': 1.5},
    'pro':   {'max_sites': 10, 'max_designs': 50, 'bot_mult': 2.2},
}

ROLE_CHANGE_COOLDOWN_HOURS = 24


class PlayerProfile(models.Model):
    ROLE_CHOICES = [
        ('designer', 'Дизайнер'),
        ('programmer', 'Программист'),
        ('marketer', 'Маркетолог'),
        ('lawyer', 'Цифровой юрист'),
        ('hacker', 'Хакер'),
        ('investor', 'Инвестор'),
        ('seo', 'SEO-специалист'),
    ]
    TIER_CHOICES = [
        ('free', 'Free'),
        ('basic', 'Basic'),
        ('pro', 'Pro'),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='game_profile')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, blank=True, default='')
    role_changed_at = models.DateTimeField(null=True, blank=True)
    display_name = models.CharField(max_length=120, default='Игрок')
    avatar_url = models.CharField(max_length=255, default='')
    district_index = models.IntegerField(default=0)
    cell_index = models.IntegerField(default=0)
    building_level = models.IntegerField(default=1)
    coins = models.BigIntegerField(default=1000)
    reputation = models.IntegerField(default=0)
    last_income_at = models.DateTimeField(null=True, blank=True)
    subscription_tier = models.CharField(max_length=10, choices=TIER_CHOICES, default='free')
    subscription_until = models.DateTimeField(null=True, blank=True)
    level = models.IntegerField(default=1)
    xp = models.IntegerField(default=0)
    is_demo = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"

    @property
    def site(self):
        s = self.sites.filter(is_current=True).first()
        if s:
            return s
        return self.sites.first()

    def ensure_site(self):
        s = self.sites.filter(is_current=True).first()
        if s:
            return s
        s = self.sites.first()
        if s:
            s.is_current = True
            s.save(update_fields=['is_current'])
            return s
        return PlayerSite.objects.create(player=self, is_current=True, title='Мой Сайт')

    @property
    def site_count(self):
        return self.sites.count()

    @property
    def unread_count(self):
        return self.notifications.filter(is_read=False).count()

    def has_active_subscription(self):
        if self.subscription_tier == 'free':
            return False
        if not self.subscription_until:
            return False
        return self.subscription_until > timezone.now()

    def effective_tier(self):
        if self.subscription_tier == 'free':
            return 'free'
        if self.subscription_until and self.subscription_until > timezone.now():
            return self.subscription_tier
        return 'free'

    def subscription_limit(self, key):
        tier = self.effective_tier()
        return SUBSCRIPTION_LIMITS.get(tier, SUBSCRIPTION_LIMITS['free']).get(key)

    def can_change_role(self, cooldown_hours=ROLE_CHANGE_COOLDOWN_HOURS):
        if not self.role:
            return True, None
        if not self.role_changed_at:
            return True, None
        elapsed = timezone.now() - self.role_changed_at
        cooldown = timedelta(hours=cooldown_hours)
        if elapsed >= cooldown:
            return True, None
        return False, (cooldown - elapsed)

    def total_traffic(self):
        from django.db.models import Sum
        return self.sites.aggregate(t=Sum('traffic'))['t'] or 0


class PlayerSite(models.Model):
    player = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='sites')
    title = models.CharField(max_length=160, default='Мой Сайт')
    description = models.TextField(default='')
    bg_color = models.CharField(max_length=80, default='#f8f9fa')
    level = models.IntegerField(default=1)
    traffic = models.IntegerField(default=0)
    defense = models.IntegerField(default=10)
    hacked_until = models.DateTimeField(null=True, blank=True)
    design = models.ForeignKey('Design', null=True, blank=True, on_delete=models.SET_NULL)
    full_html = models.TextField(blank=True, default='')
    is_current = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    domain_name = models.CharField(max_length=80, blank=True, default='')
    seo_title = models.CharField(max_length=160, blank=True, default='')
    seo_description = models.TextField(blank=True, default='')
    seo_keywords = models.CharField(max_length=255, blank=True, default='')
    seo_score = models.IntegerField(default=0)
    defense_bonus = models.IntegerField(default=0)
    insurance_until = models.DateTimeField(null=True, blank=True)
    is_rented_out = models.BooleanField(default=False)

    class Meta:
        ordering = ['-is_current', '-created_at']

    def __str__(self):
        return f"{self.title} ({self.player.display_name})"

    def save(self, *args, **kwargs):
        if self.pk is None and not PlayerSite.objects.filter(player=self.player).exists():
            self.is_current = True
        super().save(*args, **kwargs)
        if self.is_current:
            PlayerSite.objects.filter(player=self.player, is_current=True).exclude(pk=self.pk).update(is_current=False)

    def is_hacked(self):
        return bool(self.hacked_until and self.hacked_until > timezone.now())

    def has_insurance(self):
        return bool(self.insurance_until and self.insurance_until > timezone.now())

    def alliance_bonus(self):
        member = self.player.alliances.select_related('alliance').first()
        if not member:
            return 1.0, 0
        a = member.alliance
        return (1.0 + a.traffic_bonus_pct / 100.0), a.defense_bonus

    def effective_defense(self):
        d = self.defense
        d += self.level * 2
        d += self.defense_bonus
        if self.design:
            d += (self.design.quality or 0) * 3
        d += max(0, self.player.reputation) // 2
        _, ab = self.alliance_bonus()
        d += ab
        if self.is_hacked():
            d = int(d * 0.5)
        return max(1, d)

    def traffic_cap(self):
        return 50 * self.level * self.level

    def refresh_level(self):
        changed = False
        while self.traffic >= self.traffic_cap() and self.level < 20:
            self.level += 1
            changed = True
        if changed:
            self.save(update_fields=['level'])
        return changed

    def bot_traffic_rate(self):
        base = 2 + self.level * 2
        if self.design:
            base += (self.design.quality or 0) * 2
        base += max(0, self.player.reputation) // 4
        base += self.seo_score // 3
        tm, _ = self.alliance_bonus()
        base = int(base * tm)
        if self.is_hacked():
            base = int(base * 0.3)
        return max(1, base)

    # ================== «РЕАЛИСТИЧНЫЕ» МЕТРИКИ ==================

    @property
    def visitors_today(self):
        log = self.traffic_logs.filter(date=timezone.now().date()).first()
        return log.bots_gained if log else 0

    @property
    def visitors_now(self):
        """Live-счётчик: меняется раз в 30 сек, выглядит живым."""
        import random
        now = timezone.now()
        seed = int(now.timestamp() // 30)
        base = max(0, self.visitors_today // 20)
        if base == 0:
            base = 3
        random.seed(self.id * 1000 + seed)
        return random.randint(0, base)

    @property
    def page_views(self):
        return int(self.traffic * 2.4)

    @property
    def unique_visitors(self):
        return int(self.traffic * 0.72)

    @property
    def page_views_today(self):
        return int(self.visitors_today * 2.4)

    @property
    def bounce_rate(self):
        base = 55 - self.level * 1.5
        return round(max(28, min(55, base)), 1)

    @property
    def avg_time_seconds(self):
        base = 45 + self.level * 8
        return max(45, min(240, base))

    @property
    def avg_time_str(self):
        s = self.avg_time_seconds
        if s < 60:
            return f"{s} сек"
        return f"{s // 60}м {s % 60}с"

    @property
    def uptime_pct(self):
        if self.is_hacked():
            return 94.2
        return round(99.5 + min(0.4, self.level * 0.02), 2)

    @property
    def is_online(self):
        return not self.is_hacked()

    @property
    def domain_display(self):
        if self.domain_name:
            return self.domain_name
        return f"site{self.id}.osa.gg"

    @property
    def url(self):
        return f"https://{self.domain_display}/"

    @property
    def conversions_today(self):
        an = self.analytics.filter(date=timezone.now().date()).first()
        return an.conversions if an else 0

    @property
    def conversion_rate(self):
        v = self.visitors_today
        if v <= 0:
            return 0.0
        return round((self.conversions_today / v) * 100, 1)

    @property
    def traffic_sources(self):
        """Распределение источников трафика в процентах."""
        organic = min(60, 20 + self.seo_score // 2)
        from django.db.models import Sum
        camp = self.campaigns.aggregate(t=Sum('boost'))['t'] or 0
        ads = 0
        if self.traffic > 0:
            ads = min(50, int((camp / max(1, self.traffic)) * 100))
        direct = max(10, 35 - organic // 3)
        referral = max(5, 100 - organic - ads - direct)
        total = organic + ads + direct + referral
        if total <= 0:
            return {'organic': 0, 'ads': 0, 'direct': 0, 'referral': 0}
        return {
            'organic': round(organic / total * 100),
            'ads': round(ads / total * 100),
            'direct': round(direct / total * 100),
            'referral': round(referral / total * 100),
        }

    @property
    def top_pages(self):
        t = self.traffic
        return [
            {'path': '/',           'title': 'Главная',    'views': t,             'unique': int(t * 0.72)},
            {'path': '/catalog',    'title': 'Каталог',    'views': int(t * 0.55), 'unique': int(t * 0.42)},
            {'path': '/about',      'title': 'О нас',      'views': int(t * 0.32), 'unique': int(t * 0.28)},
            {'path': '/contacts',   'title': 'Контакты',   'views': int(t * 0.18), 'unique': int(t * 0.15)},
        ]


class SiteBlock(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='blocks')
    block_type = models.CharField(max_length=40, default='text_normal')
    content = models.TextField(default='')
    order = models.IntegerField(default=0)

    class Meta:
        ordering = ['order']


class TrafficLog(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='traffic_logs')
    date = models.DateField()
    traffic = models.IntegerField(default=0)
    bots_gained = models.IntegerField(default=0)
    income_earned = models.IntegerField(default=0)

    class Meta:
        unique_together = [('site', 'date')]
        ordering = ['-date']


class Design(models.Model):
    author = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='designs')
    title = models.CharField(max_length=120)
    description = models.TextField(default='')
    preview_html = models.TextField(default='')
    style = models.CharField(max_length=60, default='minimal')
    quality = models.IntegerField(default=1)
    price = models.BigIntegerField(default=100)
    is_listed = models.BooleanField(default=False)
    is_sold = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def style_hash(self):
        return f"{self.style}:{self.quality}"


class ServiceOffer(models.Model):
    KIND_CHOICES = [('marketing', 'Маркетинг'), ('law', 'Юридика'), ('seo', 'SEO')]
    author = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='services')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    title = models.CharField(max_length=120)
    description = models.TextField(default='')
    price = models.BigIntegerField(default=100)
    effect = models.IntegerField(default=1)
    is_listed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class HackOrder(models.Model):
    STATUS_CHOICES = [('open', 'Открыт'), ('taken', 'Взят'), ('done', 'Выполнен'), ('failed', 'Провален')]
    customer = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='hack_orders_created')
    target_site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='hack_orders')
    title = models.CharField(max_length=160)
    description = models.TextField(default='')
    reward = models.BigIntegerField(default=100)
    penalty = models.BigIntegerField(default=50)
    hacker = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name='hack_orders_taken')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='open')
    is_listed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class MarketListing(models.Model):
    KIND_CHOICES = [
        ('design', 'Дизайн'),
        ('site', 'Сайт'),
        ('marketing', 'Услуга маркетолога'),
        ('law', 'Юридическая услуга'),
        ('hack', 'Заказ на взлом'),
    ]
    seller = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='listings')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    design = models.ForeignKey(Design, null=True, blank=True, on_delete=models.CASCADE)
    site = models.ForeignKey(PlayerSite, null=True, blank=True, on_delete=models.CASCADE)
    service = models.ForeignKey(ServiceOffer, null=True, blank=True, on_delete=models.CASCADE)
    hack_order = models.ForeignKey(HackOrder, null=True, blank=True, on_delete=models.CASCADE)
    title = models.CharField(max_length=160)
    description = models.TextField(default='')
    price = models.BigIntegerField(default=100)
    is_active = models.BooleanField(default=True)
    is_auction = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class ReputationLog(models.Model):
    profile = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='rep_logs')
    delta = models.IntegerField()
    reason = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)


class MarketingCampaign(models.Model):
    author = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='campaigns')
    target_site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='campaigns')
    title = models.CharField(max_length=160)
    budget = models.BigIntegerField(default=50)
    boost = models.IntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)


class LegalCase(models.Model):
    STATUS_CHOICES = [
        ('open', 'Открыто'),
        ('evidence', 'Сбор доказательств'),
        ('filed', 'Иск подан'),
        ('won', 'Выиграно'),
        ('lost', 'Проиграно'),
    ]
    lawyer = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='legal_cases')
    original_design = models.ForeignKey(Design, on_delete=models.CASCADE, related_name='cases_original')
    stolen_design = models.ForeignKey(Design, on_delete=models.CASCADE, related_name='cases_stolen')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='open')
    fee = models.BigIntegerField(default=200)
    deadline = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(default='', blank=True)
    documents = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Notification(models.Model):
    KIND_CHOICES = [
        ('hack', 'Взлом'),
        ('sale', 'Продажа'),
        ('purchase', 'Покупка'),
        ('law', 'Юридическое'),
        ('system', 'Система'),
        ('bot', 'Клиенты'),
    ]
    profile = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='notifications')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='system')
    title = models.CharField(max_length=160)
    body = models.TextField(default='', blank=True)
    link = models.CharField(max_length=255, default='', blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class Alliance(models.Model):
    name = models.CharField(max_length=60, unique=True)
    tag = models.CharField(max_length=8, blank=True, default='')
    description = models.TextField(default='', blank=True)
    leader = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='led_alliances')
    max_members = models.IntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    treasury = models.BigIntegerField(default=0)
    level = models.IntegerField(default=1)
    traffic_bonus_pct = models.IntegerField(default=0)
    defense_bonus = models.IntegerField(default=0)

    def __str__(self):
        return self.name

    def member_count(self):
        return self.members.count()

    def total_traffic(self):
        from django.db.models import Sum
        return (
            PlayerSite.objects
            .filter(player__alliances__alliance=self)
            .aggregate(total=Sum('traffic'))['total'] or 0
        )


class AllianceMember(models.Model):
    ROLE_CHOICES = [('leader', 'Лидер'), ('member', 'Участник')]
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='members')
    profile = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='alliances')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='member')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('alliance', 'profile')]


class AllianceWar(models.Model):
    STATUS_CHOICES = [
        ('active', 'Активна'),
        ('won_a', 'Победа первой'),
        ('won_b', 'Победа второй'),
        ('draw', 'Ничья'),
    ]
    alliance_a = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='wars_as_a')
    alliance_b = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='wars_as_b')
    declared_by = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='wars_declared')
    started_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField()
    start_traffic_a = models.BigIntegerField(default=0)
    start_traffic_b = models.BigIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active')

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"Война #{self.id}: {self.alliance_a.name} vs {self.alliance_b.name}"

    def score_a(self):
        return max(0, self.alliance_a.total_traffic() - self.start_traffic_a)

    def score_b(self):
        return max(0, self.alliance_b.total_traffic() - self.start_traffic_b)

    def is_active(self):
        return self.status == 'active' and timezone.now() < self.ends_at

    def resolve_if_needed(self):
        if self.status != 'active':
            return False
        if timezone.now() < self.ends_at:
            return False
        sa, sb = self.score_a(), self.score_b()
        winner = None
        if sa > sb:
            self.status = 'won_a'
            winner, loser = self.alliance_a, self.alliance_b
        elif sb > sa:
            self.status = 'won_b'
            winner, loser = self.alliance_b, self.alliance_a
        else:
            self.status = 'draw'
            loser = None
        self.save()
        if winner:
            for m in winner.members.all():
                apply_rep(m.profile, 5, f'Победа в войне #{self.id} против {loser.name}')
                notify(
                    m.profile, 'system',
                    f'Альянс {winner.name} победил в войне!',
                    f'Война #{self.id} против «{loser.name}» завершена. +5 репутации.',
                    link=f'/alliances/{winner.id}/',
                )
            for m in loser.members.all():
                notify(
                    m.profile, 'system',
                    f'Альянс {loser.name} проиграл войну',
                    f'Война #{self.id} против «{winner.name}» завершена.',
                    link=f'/alliances/{loser.id}/',
                )
            log_world_event('war', f'Война #{self.id} завершена',
                            f'{winner.name} победил {loser.name}', link=f'/alliances/{winner.id}/')
        else:
            for a in (self.alliance_a, self.alliance_b):
                for m in a.members.all():
                    notify(m.profile, 'system', f'Война #{self.id} — ничья', link=f'/alliances/{a.id}/')
        return True


class Auction(models.Model):
    listing = models.OneToOneField(MarketListing, on_delete=models.CASCADE, related_name='auction')
    seller = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='auctions_out')
    start_price = models.BigIntegerField(default=10)
    current_bid = models.BigIntegerField(default=0)
    current_bidder = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name='auctions_lead')
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AuctionBid(models.Model):
    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name='bids')
    bidder = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE)
    amount = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-amount', '-created_at']


class SiteOrder(models.Model):
    STATUS_CHOICES = [
        ('open', 'Открыт'),
        ('taken', 'Взят'),
        ('submitted', 'Сдан'),
        ('done', 'Завершён'),
        ('cancelled', 'Отменён'),
    ]
    customer = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='orders_created')
    programmer = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name='orders_taken')
    title = models.CharField(max_length=160)
    description = models.TextField(default='')
    budget = models.BigIntegerField(default=500)
    deadline = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    result_html = models.TextField(default='', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class SiteRental(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='rentals')
    landlord = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='rentals_out')
    tenant = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name='rentals_in')
    price_per_day = models.BigIntegerField(default=50)
    started_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    total_paid = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['-started_at']


class SiteTemplate(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(default='')
    category = models.CharField(max_length=40, default='general')
    blocks = models.JSONField(default=list)
    bg_color = models.CharField(max_length=80, default='#f8f9fa')
    is_system = models.BooleanField(default=True)
    author = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name='templates')
    uses = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uses', '-created_at']


class SiteAnalytics(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='analytics')
    date = models.DateField()
    visits = models.IntegerField(default=0)
    unique_visits = models.IntegerField(default=0)
    conversions = models.IntegerField(default=0)
    bounce_rate = models.FloatField(default=0.0)

    class Meta:
        unique_together = [('site', 'date')]
        ordering = ['-date']


class RoleLevel(models.Model):
    profile = models.OneToOneField(PlayerProfile, on_delete=models.CASCADE, related_name='role_level')
    level = models.IntegerField(default=1)
    xp = models.IntegerField(default=0)
    total_xp = models.IntegerField(default=0)
    perk_design_quality = models.IntegerField(default=0)
    perk_programmer_speed = models.IntegerField(default=0)
    perk_marketer_boost = models.IntegerField(default=0)
    perk_lawyer_fee = models.IntegerField(default=0)
    perk_hacker_chance = models.IntegerField(default=0)
    perk_investor_return = models.IntegerField(default=0)
    perk_seo_score = models.IntegerField(default=0)

    def xp_to_next(self):
        return self.level * 100

    def add_xp(self, amount):
        self.xp += amount
        self.total_xp += amount
        while self.xp >= self.xp_to_next() and self.level < 50:
            self.xp -= self.xp_to_next()
            self.level += 1
        self.save()


class Achievement(models.Model):
    key = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField()
    icon = models.CharField(max_length=20, default='🏆')
    xp_reward = models.IntegerField(default=0)
    coins_reward = models.BigIntegerField(default=0)


class PlayerAchievement(models.Model):
    profile = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='achievements')
    achievement = models.ForeignKey(Achievement, on_delete=models.CASCADE)
    earned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('profile', 'achievement')]
        ordering = ['-earned_at']


class WorldEvent(models.Model):
    kind = models.CharField(max_length=40, default='info')
    title = models.CharField(max_length=200)
    body = models.TextField(default='', blank=True)
    link = models.CharField(max_length=255, default='', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AllianceTreasuryLog(models.Model):
    KIND_CHOICES = [('deposit', 'Взнос'), ('withdraw', 'Вывод'), ('bonus', 'Бонус')]
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='treasury_logs')
    profile = models.ForeignKey(PlayerProfile, null=True, blank=True, on_delete=models.SET_NULL)
    amount = models.BigIntegerField()
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    reason = models.CharField(max_length=200, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AllianceMessage(models.Model):
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='messages')
    author = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class AllianceTreaty(models.Model):
    KIND_CHOICES = [('nap', 'Пакт о ненападении'), ('alliance', 'Союз')]
    STATUS_CHOICES = [('pending', 'Ожидает'), ('active', 'Активен'), ('rejected', 'Отклонён'), ('expired', 'Истёк')]
    alliance_a = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='treaties_as_a')
    alliance_b = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name='treaties_as_b')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_by = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='treaties_created')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class HackLog(models.Model):
    hacker = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='hack_logs')
    target_site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='hack_logs')
    order = models.ForeignKey(HackOrder, null=True, blank=True, on_delete=models.SET_NULL)
    success = models.BooleanField(default=False)
    chance = models.FloatField(default=0.0)
    reward = models.BigIntegerField(default=0)
    penalty = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class DefenseUpgrade(models.Model):
    KINDS = [('firewall', 'Фаервол'), ('antivirus', 'Антивирус'), ('backup', 'Резервные копии')]
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='upgrades')
    kind = models.CharField(max_length=40, choices=KINDS, default='firewall')
    level = models.IntegerField(default=1)
    bonus = models.IntegerField(default=5)
    cost = models.BigIntegerField(default=100)
    purchased_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-purchased_at']


class SiteInsurance(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='insurances')
    cost = models.BigIntegerField(default=200)
    payout = models.BigIntegerField(default=500)
    until = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SiteCollaborator(models.Model):
    site = models.ForeignKey(PlayerSite, on_delete=models.CASCADE, related_name='collaborators')
    profile = models.ForeignKey(PlayerProfile, on_delete=models.CASCADE, related_name='collaborations')
    can_edit = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('site', 'profile')]


# ============ ХЕЛПЕРЫ ============

def resolve_ended_wars():
    now = timezone.now()
    resolved = 0
    for war in AllianceWar.objects.filter(status='active', ends_at__lte=now):
        if war.resolve_if_needed():
            resolved += 1
    return resolved


def notify(profile, kind, title, body='', link=''):
    return Notification.objects.create(profile=profile, kind=kind, title=title, body=body, link=link)


def apply_rep(profile, delta, reason):
    profile.reputation += delta
    profile.save(update_fields=['reputation'])
    ReputationLog.objects.create(profile=profile, delta=delta, reason=reason)
    return profile.reputation


def log_world_event(kind, title, body='', link=''):
    return WorldEvent.objects.create(kind=kind, title=title, body=body, link=link)


def add_role_xp(profile, amount, reason=''):
    rl, _ = RoleLevel.objects.get_or_create(profile=profile)
    rl.add_xp(amount)
    return rl


def check_achievements(profile):
    earned_ids = set(PlayerAchievement.objects.filter(profile=profile).values_list('achievement_id', flat=True))
    rules = {
        'first_site':       lambda p: p.sites.count() >= 1,
        'five_sites':       lambda p: p.sites.count() >= 5,
        'first_design':     lambda p: p.designs.count() >= 1,
        'ten_designs':      lambda p: p.designs.count() >= 10,
        'rich':             lambda p: p.coins >= 10000,
        'influencer':       lambda p: p.total_traffic() >= 500,
        'famous':           lambda p: p.total_traffic() >= 5000,
        'popular':          lambda p: p.reputation >= 50,
        'alliance_member':  lambda p: p.alliances.exists(),
        'war_veteran':      lambda p: p.wars_declared.exists(),
        'hacker_pro':       lambda p: p.hack_logs.filter(success=True).count() >= 5,
        'lawyer_pro':       lambda p: p.legal_cases.filter(status='won').count() >= 3,
        'subscriber':       lambda p: p.effective_tier() != 'free',
    }
    newly = []
    for ach in Achievement.objects.all():
        if ach.id in earned_ids:
            continue
        rule = rules.get(ach.key)
        if rule and rule(profile):
            PlayerAchievement.objects.create(profile=profile, achievement=ach)
            if ach.xp_reward:
                add_role_xp(profile, ach.xp_reward)
            if ach.coins_reward:
                profile.coins += ach.coins_reward
                profile.save(update_fields=['coins'])
            notify(profile, 'system', f'🏆 Достижение: {ach.name}',
                   f'{ach.description} (+{ach.xp_reward} XP, +{ach.coins_reward} монет)')
            newly.append(ach)
    return newly


def apply_income(profile, now=None):
    now = now or timezone.now()
    site = profile.site
    if not site:
        profile.last_income_at = now
        profile.save(update_fields=['last_income_at'])
        return 0
    if not profile.last_income_at:
        profile.last_income_at = now
        profile.save(update_fields=['last_income_at'])
        return 0
    PERIOD_SECONDS = 300
    elapsed = (now - profile.last_income_at).total_seconds()
    if elapsed < PERIOD_SECONDS:
        return 0
    ticks = int(elapsed // PERIOD_SECONDS)
    if ticks <= 0:
        return 0
    earned = 0
    if site.traffic > 0:
        base = int((site.traffic ** 0.5) * (1 + site.level * 0.1))
        earned = base * ticks
    bot_mult = profile.subscription_limit('bot_mult') or 1.0
    bots_per_tick = int(site.bot_traffic_rate() * bot_mult)
    bots_gain = bots_per_tick * ticks
    old_traffic = site.traffic
    site.traffic = min(site.traffic_cap() * 2, site.traffic + bots_gain)
    actual_bots = site.traffic - old_traffic
    if profile.coins < 0:
        profile.coins = 0
    profile.coins += earned
    profile.last_income_at = now
    profile.save(update_fields=['coins', 'last_income_at'])
    if actual_bots > 0 or earned > 0:
        site.refresh_level()
        site.save(update_fields=['traffic', 'level'])
        today = now.date()
        log, _ = TrafficLog.objects.get_or_create(site=site, date=today)
        log.traffic = site.traffic
        log.bots_gained = (log.bots_gained or 0) + actual_bots
        log.income_earned = (log.income_earned or 0) + earned
        log.save()
        an, _ = SiteAnalytics.objects.get_or_create(site=site, date=today)
        an.visits += actual_bots
        an.unique_visits += max(1, actual_bots // 3)
        an.conversions += max(0, earned // 10)
        an.save()
    if actual_bots >= 5:
        last_bot_notif = profile.notifications.filter(
            kind='bot', created_at__gte=now - timedelta(hours=1)
        ).first()
        if not last_bot_notif:
            tier = profile.effective_tier()
            bonus = ''
            if tier == 'basic':
                bonus = ' (Basic ×1.5)'
            elif tier == 'pro':
                bonus = ' (Pro ×2.2)'
            notify(
                profile, 'bot',
                f'Пришло {actual_bots} клиентов-ботов{bonus}',
                f'Трафик сайта «{site.title}» вырос до {site.traffic}. Пассивный доход: +{earned} монет.',
                link=f'/site/{profile.id}/',
            )
    return earned


def sync_site_stats(site):
    if site.design and site.design.quality:
        site.defense = 10 + (site.design.quality or 0) * 2
    site.refresh_level()
    site.save(update_fields=['defense', 'level'])
    return site


def resolve_hack_order(order, hacker):
    import random
    chance = 0.6 + hacker.reputation * 0.02 - order.target_site.effective_defense() * 0.005
    chance = max(0.15, min(0.95, chance))
    try:
        rl = hacker.role_level
        chance = min(0.98, chance + rl.perk_hacker_chance * 0.02)
    except RoleLevel.DoesNotExist:
        pass
    success = random.random() < chance
    if success:
        order.status = 'done'
        order.hacker = hacker
        order.save()
        hacker.coins += order.reward
        hacker.save(update_fields=['coins'])
        apply_rep(hacker, 2, f'Успешный взлом заказа #{order.id}')
        add_role_xp(hacker, 25, 'hack')
        site = order.target_site
        site.hacked_until = timezone.now() + timedelta(hours=6)
        site.save()
        if site.has_insurance():
            ins = site.insurances.filter(is_active=True).order_by('-until').first()
            if ins:
                site.player.coins += ins.payout
                site.player.save(update_fields=['coins'])
                notify(site.player, 'hack', 'Страховка выплачена',
                       f'Сайт «{site.title}» взломан. Выплата {ins.payout} монет.')
        HackLog.objects.create(hacker=hacker, target_site=site, order=order,
                               success=True, chance=chance, reward=order.reward)
        notify(order.customer, 'hack', f'Сайт «{site.title}» взломан',
               f'Заказ #{order.id} выполнен хакером {hacker.display_name}.',
               link=f'/site/{site.player.id}/{site.id}/')
        log_world_event('hack', f'{hacker.display_name} взломал сайт {site.title}',
                        link=f'/site/{site.player.id}/{site.id}/')
        return True, f'✅ ВЗЛОМ УСПЕШЕН! +{order.reward} монет, +2 репутации'
    else:
        order.status = 'failed'
        order.hacker = hacker
        order.save()
        hacker.coins = max(0, hacker.coins - order.penalty)
        hacker.save(update_fields=['coins'])
        apply_rep(hacker, -1, f'Провал заказа #{order.id}')
        customer = order.customer
        customer.coins += order.reward + order.penalty
        customer.save(update_fields=['coins'])
        HackLog.objects.create(hacker=hacker, target_site=order.target_site, order=order,
                               success=False, chance=chance, penalty=order.penalty)
        notify(customer, 'hack', f'Заказ #{order.id} провален',
               f'Хакер {hacker.display_name} не справился. Возврат {order.reward} + штраф {order.penalty}.')
        notify(hacker, 'hack', f'Провал заказа #{order.id}',
               f'Штраф {order.penalty} монет, репутация −1.')
        return False, f'❌ ПРОВАЛ! -{order.penalty} монет, -1 репутации.'


def finish_ended_auctions():
    now = timezone.now()
    ended = Auction.objects.filter(is_active=True, ends_at__lte=now)
    count = 0
    for auc in ended:
        auc.is_active = False
        auc.save()
        listing = auc.listing
        if auc.current_bidder and auc.current_bid >= auc.start_price:
            buyer = auc.current_bidder
            if buyer.coins >= auc.current_bid:
                buyer.coins -= auc.current_bid
                buyer.save(update_fields=['coins'])
                auc.seller.coins += auc.current_bid
                auc.seller.save(update_fields=['coins'])
                listing.is_active = False
                listing.save()
                if listing.kind == 'design' and listing.design:
                    listing.design.is_sold = True
                    listing.design.is_listed = False
                    listing.design.save()
                    buyer_site = buyer.ensure_site()
                    buyer_site.design = listing.design
                    buyer_site.save()
                    sync_site_stats(buyer_site)
                elif listing.kind == 'site' and listing.site:
                    sold = listing.site
                    was_current = sold.is_current
                    sold.player = buyer
                    sold.is_current = False
                    sold.save()
                    if was_current:
                        new_cur = auc.seller.sites.first()
                        if new_cur:
                            new_cur.is_current = True
                            new_cur.save()
                    if not buyer.sites.filter(is_current=True).exists():
                        sold.is_current = True
                        sold.save()
                notify(auc.seller, 'sale', f'Аукцион закрыт: продан лот «{listing.title}»',
                       f'Покупатель: {buyer.display_name}. +{auc.current_bid} монет.')
                notify(buyer, 'purchase', f'Вы выиграли аукцион: «{listing.title}»',
                       f'Цена: {auc.current_bid} монет.')
        else:
            listing.is_active = False
            listing.save()
            notify(auc.seller, 'system', f'Аукцион по лоту «{listing.title}» не состоялся',
                   'Не было ставок.')
        count += 1
    return count


def resolve_ended_rentals():
    now = timezone.now()
    ended = SiteRental.objects.filter(is_active=True, ends_at__lte=now)
    count = 0
    for r in ended:
        r.is_active = False
        r.save()
        r.site.is_rented_out = False
        r.site.save(update_fields=['is_rented_out'])
        if r.tenant:
            notify(r.tenant, 'system', f'Аренда сайта «{r.site.title}» завершена', link='/rentals/')
        notify(r.landlord, 'system', f'Аренда вашего сайта «{r.site.title}» завершена', link='/rentals/')
        count += 1
    return count