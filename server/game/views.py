import json
import random
import re
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Q, Sum, Count
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render, get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import (
    PlayerProfile, PlayerSite, SiteBlock, Design,
    ServiceOffer, HackOrder, MarketListing, ReputationLog,
    MarketingCampaign, LegalCase, Notification,
    Alliance, AllianceMember, TrafficLog,
    AllianceWar, SUBSCRIPTION_LIMITS,
    notify, apply_rep, apply_income, sync_site_stats,
    resolve_ended_wars, log_world_event, add_role_xp, check_achievements,
    resolve_hack_order, finish_ended_auctions, resolve_ended_rentals,
    Auction, AuctionBid, SiteOrder, SiteRental, SiteTemplate,
    SiteAnalytics, RoleLevel, Achievement, PlayerAchievement,
    WorldEvent, AllianceTreasuryLog, AllianceMessage, AllianceTreaty,
    HackLog, DefenseUpgrade, SiteInsurance, SiteCollaborator,
)

NEW_SITE_COST = 100

SUBSCRIPTION_PRICES = {
    'basic': {'coins': 500, 'days': 7},
    'pro':   {'coins': 2000, 'days': 30},
}
TIER_ORDER = {'free': 0, 'basic': 1, 'pro': 2}

ACHIEVEMENT_CATEGORIES = {
    'first_site': 'Сайты', 'five_sites': 'Сайты',
    'first_design': 'Дизайны', 'ten_designs': 'Дизайны',
    'rich': 'Богатство',
    'influencer': 'Популярность', 'famous': 'Популярность', 'popular': 'Популярность',
    'alliance_member': 'Альянсы', 'war_veteran': 'Альянсы',
    'hacker_pro': 'Роли', 'lawyer_pro': 'Роли',
    'subscriber': 'Подписка',
}


# ==================== HTML SANITIZER ====================

_SCRIPT_BLOCK_RE = re.compile(
    r'<\s*(script|iframe|object|embed|form)\b[^>]*>.*?<\s*/\s*\1\s*>',
    re.IGNORECASE | re.DOTALL,
)
_SCRIPT_SELF_RE = re.compile(
    r'<\s*(script|iframe|object|embed)\b[^>]*/\s*>',
    re.IGNORECASE,
)
_ON_ATTR_RE = re.compile(
    r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)',
    re.IGNORECASE,
)
_JS_URL_RE = re.compile(
    r'(href|src|xlink:href)\s*=\s*(["\'])\s*javascript:[^"\']*\2',
    re.IGNORECASE,
)
_STYLE_BAD_RE = re.compile(
    r'(url\s*\(|expression\s*\(|@import)',
    re.IGNORECASE,
)


def sanitize_html(html):
    """Удаляет опасные теги/атрибуты. Возвращает безопасный HTML."""
    if not html:
        return ''
    html = _SCRIPT_BLOCK_RE.sub('', html)
    html = _SCRIPT_SELF_RE.sub('', html)
    html = _ON_ATTR_RE.sub('', html)
    html = _JS_URL_RE.sub(lambda m: f'{m.group(1)}={m.group(2)}#{m.group(2)}', html)

    def _clean_style(m):
        if _STYLE_BAD_RE.search(m.group(2)):
            return f'{m.group(1)}=""'
        return m.group(0)
    html = re.sub(r'(style\s*=\s*)(["\'])(.*?)\2', _clean_style, html, flags=re.DOTALL | re.IGNORECASE)
    return html


# ==================== ACHIEVEMENT PROGRESS ====================

def _achievement_progress(profile, key):
    if key == 'first_site':
        n = profile.sites.count(); return (min(n, 1), 1, min(100, n * 100))
    if key == 'five_sites':
        n = profile.sites.count(); return (min(n, 5), 5, min(100, int(n / 5 * 100)))
    if key == 'first_design':
        n = profile.designs.count(); return (min(n, 1), 1, min(100, n * 100))
    if key == 'ten_designs':
        n = profile.designs.count(); return (min(n, 10), 10, min(100, int(n / 10 * 100)))
    if key == 'rich':
        c = profile.coins; return (min(c, 10000), 10000, min(100, int(c / 10000 * 100)))
    if key == 'influencer':
        t = profile.total_traffic(); return (min(t, 500), 500, min(100, int(t / 500 * 100)))
    if key == 'famous':
        t = profile.total_traffic(); return (min(t, 5000), 5000, min(100, int(t / 5000 * 100)))
    if key == 'popular':
        r = max(0, profile.reputation); return (min(r, 50), 50, min(100, int(r / 50 * 100)))
    if key == 'alliance_member':
        h = profile.alliances.exists(); return (1 if h else 0, 1, 100 if h else 0)
    if key == 'war_veteran':
        h = profile.wars_declared.exists(); return (1 if h else 0, 1, 100 if h else 0)
    if key == 'hacker_pro':
        n = profile.hack_logs.filter(success=True).count()
        return (min(n, 5), 5, min(100, int(n / 5 * 100)))
    if key == 'lawyer_pro':
        n = profile.legal_cases.filter(status='won').count()
        return (min(n, 3), 3, min(100, int(n / 3 * 100)))
    if key == 'subscriber':
        h = profile.effective_tier() != 'free'; return (1 if h else 0, 1, 100 if h else 0)
    return (0, 1, 0)


# ==================== AUTH ====================

def login_view(request):
    if request.user.is_authenticated:
        return redirect('map_page')
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        if not username:
            return render(request, 'game/login.html', {'error': 'Введите никнейм'})
        user, created = User.objects.get_or_create(username=username)
        if created:
            user.set_password('devpass')
            user.save()
            profile = PlayerProfile.objects.create(user=user, display_name=username)
            profile.ensure_site()
        else:
            profile = getattr(user, 'game_profile', None)
            if profile:
                profile.ensure_site()
        user = authenticate(request, username=username, password='devpass')
        if user is None:
            login(request, User.objects.get(username=username))
        else:
            login(request, user)
        return redirect('map_page')
    return render(request, 'game/login.html')


@require_POST
def logout_view(request):
    auth_logout(request)
    return redirect('login')


# ==================== MAP / ROLE ====================

def _build_districts_context():
    districts = {}
    for profile in PlayerProfile.objects.select_related('user').all():
        districts.setdefault(profile.district_index, []).append(profile)
    return districts


@login_required
def map_page(request):
    resolve_ended_wars()
    finish_ended_auctions()
    resolve_ended_rentals()
    profile = request.user.game_profile
    if not profile.role:
        return redirect('role_choose')
    profile.ensure_site()
    income = apply_income(profile)
    check_achievements(profile)
    districts = _build_districts_context()
    leaderboard = PlayerSite.objects.select_related('player').order_by('-traffic')[:10]
    role_templates = {
        'designer': 'game/map_designer.html',
        'programmer': 'game/map_programmer.html',
        'marketer': 'game/map_marketer.html',
        'lawyer': 'game/map_lawyer.html',
        'hacker': 'game/map_hacker.html',
        'investor': 'game/map_designer.html',
        'seo': 'game/map_designer.html',
    }
    template_name = role_templates.get(profile.role, 'game/map_designer.html')
    return render(request, template_name, {
        'districts': districts,
        'current_player': profile,
        'income_earned': income,
        'leaderboard': leaderboard,
    })


@login_required
def map_hacker_page(request):
    profile = request.user.game_profile
    if not profile.role:
        return redirect('role_choose')
    districts = _build_districts_context()
    return render(request, 'game/map_hacker.html', {
        'districts': districts,
        'current_player': profile,
    })


@login_required
def role_choose(request):
    profile = request.user.game_profile
    can_change, remaining = profile.can_change_role()
    cooldown_hours = (int(remaining.total_seconds() // 3600) + 1) if remaining else 0
    roles = [
        {'key': 'designer', 'name': 'Дизайнер', 'icon': '🎨', 'desc': 'Создаёт дизайны сайтов и продаёт их на рынке', 'enabled': True},
        {'key': 'programmer', 'name': 'Программист', 'icon': '💻', 'desc': 'Пишет код сайтов, создаёт серверы и шаблоны', 'enabled': True},
        {'key': 'marketer', 'name': 'Маркетолог', 'icon': '📈', 'desc': 'Запускает рекламные кампании, нагоняет трафик', 'enabled': True},
        {'key': 'lawyer', 'name': 'Цифровой юрист', 'icon': '⚖️', 'desc': 'Защищает авторские права на дизайны', 'enabled': True},
        {'key': 'hacker', 'name': 'Хакер', 'icon': '🕶️', 'desc': 'Взламывает сайты конкурентов за награду', 'enabled': True},
        {'key': 'investor', 'name': 'Инвестор', 'icon': '💼', 'desc': 'Вкладывает монеты в чужие сайты и получает дивиденды', 'enabled': True},
        {'key': 'seo', 'name': 'SEO-специалист', 'icon': '🔍', 'desc': 'Продвигает сайты в выдаче, увеличивает органический трафик', 'enabled': True},
    ]
    return render(request, 'game/role_choose.html', {
        'profile': profile,
        'roles': roles,
        'current_role': profile.role,
        'can_change': can_change,
        'cooldown_hours': cooldown_hours,
    })


@csrf_exempt
@login_required
@require_POST
def role_select(request):
    role = (request.POST.get('role') or '').strip()
    profile = request.user.game_profile
    valid_roles = {r[0] for r in PlayerProfile.ROLE_CHOICES}
    if role not in valid_roles:
        return JsonResponse({'ok': False, 'error': 'Неверная роль'}, status=400)
    can_change, remaining = profile.can_change_role()
    if not can_change:
        hours = int(remaining.total_seconds() // 3600) + 1
        return JsonResponse({'ok': False, 'error': f'Смена роли будет доступна через ~{hours} ч'}, status=400)
    if profile.role == role:
        return JsonResponse({'ok': False, 'error': 'Вы уже в этой роли'}, status=400)
    profile.role = role
    profile.role_changed_at = timezone.now()
    profile.save(update_fields=['role', 'role_changed_at'])
    return JsonResponse({'ok': True, 'redirect': '/map/'})


@login_required
@require_POST
def subscription_buy(request):
    profile = request.user.game_profile
    tier = (request.POST.get('tier') or '').strip()
    if tier not in SUBSCRIPTION_PRICES:
        return JsonResponse({'ok': False, 'error': 'Неверный тариф'}, status=400)
    info = SUBSCRIPTION_PRICES[tier]
    current = profile.effective_tier()
    if TIER_ORDER[tier] < TIER_ORDER[current]:
        return JsonResponse({'ok': False, 'error': f'Нельзя понизить подписку с {current.upper()} до {tier.upper()}'})
    if profile.coins < info['coins']:
        return JsonResponse({'ok': False, 'error': f'Нужно {info["coins"]} монет, у вас {profile.coins}'})
    profile.coins -= info['coins']
    if tier == current and profile.subscription_until and profile.subscription_until > timezone.now():
        profile.subscription_until = profile.subscription_until + timedelta(days=info['days'])
    else:
        profile.subscription_tier = tier
        profile.subscription_until = timezone.now() + timedelta(days=info['days'])
    profile.save(update_fields=['coins', 'subscription_tier', 'subscription_until'])
    notify(profile, 'system', f'Подписка {tier.upper()} активирована',
           f'Действует до {profile.subscription_until.strftime("%d.%m.%Y %H:%M")}.', link='/profile/')
    return JsonResponse({'ok': True, 'tier': tier})


# ==================== SITE ====================

@login_required
def player_site_page(request, player_id, site_id=None):
    profile = get_object_or_404(PlayerProfile, id=player_id)
    if site_id is not None:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    return render(request, 'game/player_site.html', {'player': profile, 'site': site})


@login_required
def site_editor(request, player_id, site_id=None):
    profile = get_object_or_404(PlayerProfile, id=player_id)
    if profile.user_id != request.user.id:
        return redirect('map_page')
    if site_id is not None:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    blocks = site.blocks.all().order_by('order')
    return render(request, 'game/site_editor.html', {'player': profile, 'site': site, 'blocks': blocks})


@login_required
@require_POST
def site_save(request, player_id):
    profile = get_object_or_404(PlayerProfile, id=player_id)
    if profile.user_id != request.user.id:
        return JsonResponse({'ok': False, 'error': 'Нет доступа'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Некорректный JSON'}, status=400)
    site_id = payload.get('site_id')
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    bg_color = payload.get('bg_color')
    if bg_color:
        site.bg_color = bg_color
        site.save()
    blocks_data = payload.get('blocks') or []
    site.blocks.all().delete()
    for i, b in enumerate(blocks_data):
        SiteBlock.objects.create(
            site=site,
            block_type=b.get('type', 'text_normal'),
            content=sanitize_html(b.get('content', '')),
            order=i,
        )
    return JsonResponse({'ok': True})


@csrf_exempt
@login_required
@require_POST
def site_update(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    player_id = data.get('player_id')
    profile = get_object_or_404(PlayerProfile, id=player_id)
    if profile.user_id != request.user.id:
        return JsonResponse({'ok': False, 'error': 'Forbidden'}, status=403)
    site_id = data.get('site_id')
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    if 'title' in data:
        site.title = data['title']
    if 'description' in data:
        site.description = data['description']
    site.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@login_required
@require_POST
def site_blocks_update(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    player_id = data.get('player_id')
    block_id = data.get('block_id')
    content = sanitize_html(data.get('content', ''))
    profile = get_object_or_404(PlayerProfile, id=player_id)
    if profile.user_id != request.user.id:
        return JsonResponse({'ok': False, 'error': 'Forbidden'}, status=403)
    block = SiteBlock.objects.filter(id=block_id, site__player=profile).first()
    if block:
        block.content = content
        block.save()
        return JsonResponse({'ok': True})
    return JsonResponse({'ok': False, 'error': 'Block not found'}, status=404)


# ==================== SERVERS ====================

@login_required
def servers_list(request):
    profile = request.user.game_profile
    profile.ensure_site()
    sites = profile.sites.all().order_by('-is_current', '-created_at')
    can_create = profile.coins >= NEW_SITE_COST
    max_sites = profile.subscription_limit('max_sites') or 1
    at_limit = profile.sites.count() >= max_sites
    return render(request, 'game/servers.html', {
        'profile': profile, 'sites': sites,
        'new_site_cost': NEW_SITE_COST,
        'can_create': can_create and not at_limit,
        'at_limit': at_limit, 'max_sites': max_sites,
    })


@csrf_exempt
@login_required
@require_POST
def server_switch(request, site_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    site.is_current = True
    site.save()
    return JsonResponse({'ok': True, 'site_id': site.id})


@login_required
@require_POST
def server_create(request):
    profile = request.user.game_profile
    if profile.coins < NEW_SITE_COST:
        return JsonResponse({'ok': False, 'error': f'Нужно {NEW_SITE_COST} монет'})
    max_sites = profile.subscription_limit('max_sites') or 1
    if profile.sites.count() >= max_sites:
        return JsonResponse({'ok': False, 'error': f'Лимит вашей подписки ({profile.effective_tier()}): {max_sites} сайт(ов)'})
    title = (request.POST.get('title') or 'Новый сайт').strip()[:120]
    profile.coins -= NEW_SITE_COST
    profile.save(update_fields=['coins'])
    PlayerSite.objects.create(player=profile, title=title, is_current=False)
    return redirect('servers_list')


@login_required
@require_POST
def server_delete(request, site_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    if profile.sites.count() <= 1:
        return JsonResponse({'ok': False, 'error': 'Нельзя удалить последний сайт'})
    was_current = site.is_current
    site.delete()
    if was_current:
        new_current = profile.sites.first()
        if new_current:
            new_current.is_current = True
            new_current.save()
    return JsonResponse({'ok': True})


# ==================== WORKS ====================

@login_required
def works(request):
    profile = request.user.game_profile
    designs = profile.designs.all().order_by('-created_at')
    sites = profile.sites.all().order_by('-created_at')
    listings = profile.listings.filter(is_active=True).order_by('-created_at')
    stats = {
        'designs_count': designs.count(),
        'designs_listed': designs.filter(is_listed=True, is_sold=False).count(),
        'designs_sold': designs.filter(is_sold=True).count(),
        'sites_count': sites.count(),
        'listings_count': listings.count(),
        'total_design_value': sum(d.price for d in designs if not d.is_sold),
    }
    return render(request, 'game/works.html', {
        'profile': profile, 'designs': designs, 'sites': sites, 'listings': listings,
        'stats': stats,
    })


@login_required
def work_create(request):
    role = request.user.game_profile.role
    redirects = {
        'designer': 'designer_studio',
        'programmer': 'programmer_editor',
        'marketer': 'marketer_campaigns',
        'lawyer': 'lawyer_cases',
        'hacker': 'hacker_orders',
        'investor': 'investor_dashboard',
        'seo': 'seo_dashboard',
    }
    target = redirects.get(role)
    if target:
        return redirect(target)
    return redirect('role_choose')


# ==================== MARKET ====================

def _market_create_context(profile):
    return {
        'my_designs': profile.designs.filter(is_sold=False).order_by('-created_at'),
        'my_sites': profile.sites.all().order_by('-is_current', '-created_at'),
        'target_sites': PlayerSite.objects.exclude(player=profile).select_related('player').order_by('-traffic')[:200],
        'can_sell_site': profile.sites.count() > 1,
        'can_sell_design': profile.designs.filter(is_sold=False).exists(),
    }


@login_required
def market(request):
    profile = request.user.game_profile
    kind_filter = request.GET.get('kind', '')
    sort = request.GET.get('sort', 'new')
    only_available = request.GET.get('available', '') == '1'
    listings = MarketListing.objects.filter(is_active=True).select_related(
        'seller', 'design', 'site', 'service', 'hack_order',
        'design__author', 'site__player', 'hack_order__target_site__player',
    )
    if kind_filter in ('design', 'site', 'marketing', 'law', 'hack'):
        listings = listings.filter(kind=kind_filter)
    if only_available:
        listings = listings.filter(price__lte=profile.coins)
    if sort == 'price_asc':
        listings = listings.order_by('price')
    elif sort == 'price_desc':
        listings = listings.order_by('-price')
    elif sort == 'popular':
        if kind_filter == 'site':
            listings = listings.order_by('-site__traffic', '-created_at')
        else:
            listings = listings.order_by('-created_at')
    else:
        listings = listings.order_by('-created_at')
    return render(request, 'game/market.html', {
        'profile': profile, 'listings': listings,
        'kind_filter': kind_filter, 'sort': sort, 'only_available': only_available,
    })


@login_required
def market_create(request):
    profile = request.user.game_profile
    ctx = _market_create_context(profile)
    if request.method == 'POST':
        kind = request.POST.get('kind', 'design')
        title = (request.POST.get('title') or '').strip()[:160]
        description = (request.POST.get('description') or '').strip()
        if kind not in ('design', 'site', 'marketing', 'law', 'hack'):
            return render(request, 'game/market_create.html', {
                'profile': profile, 'error': 'Неверный тип лота', 'kind': kind, **ctx})
        try:
            price = int(request.POST.get('price', 100))
        except (ValueError, TypeError):
            price = 100
        if price < 1:
            price = 1
        if kind == 'design':
            design_id = request.POST.get('design_id')
            design = profile.designs.filter(id=design_id, is_sold=False).first()
            if not design:
                return render(request, 'game/market_create.html', {
                    'profile': profile, 'error': 'Дизайн не найден или уже продан',
                    'kind': kind, **ctx})
            if not title:
                title = design.title
            design.is_listed = True
            design.price = price
            design.save()
            MarketListing.objects.create(seller=profile, kind=kind, design=design,
                                         title=title, description=description, price=price)
        elif kind == 'site':
            if profile.sites.count() <= 1:
                return render(request, 'game/market_create.html', {
                    'profile': profile,
                    'error': 'Нельзя продать единственный сайт — у вас должен остаться хотя бы один',
                    'kind': kind, **ctx})
            site_id = request.POST.get('site_id')
            site = profile.sites.filter(id=site_id).first()
            if not site:
                return render(request, 'game/market_create.html', {
                    'profile': profile, 'error': 'Выберите сайт для продажи',
                    'kind': kind, **ctx})
            if not title:
                title = site.title
            MarketListing.objects.create(seller=profile, kind=kind, site=site,
                                         title=title, description=description, price=price)
        elif kind in ('marketing', 'law'):
            if not title:
                return render(request, 'game/market_create.html', {
                    'profile': profile, 'error': 'Введите название услуги',
                    'kind': kind, **ctx})
            service, _ = ServiceOffer.objects.get_or_create(
                author=profile, kind=kind,
                defaults={'title': title, 'price': price},
            )
            service.title = title
            service.description = description
            service.price = price
            service.is_listed = True
            service.save()
            MarketListing.objects.create(seller=profile, kind=kind, service=service,
                                         title=title, description=description, price=price)
        elif kind == 'hack':
            target_id = request.POST.get('target_site')
            target = PlayerSite.objects.filter(id=target_id).exclude(player=profile).first()
            if not target:
                return render(request, 'game/market_create.html', {
                    'profile': profile, 'error': 'Выберите цель взлома',
                    'kind': kind, **ctx})
            try:
                penalty = int(request.POST.get('penalty', 50))
            except (ValueError, TypeError):
                penalty = 50
            if penalty < 1:
                penalty = 1
            if profile.coins < price:
                return render(request, 'game/market_create.html', {
                    'profile': profile,
                    'error': f'Недостаточно монет для награды (нужно {price}, у вас {profile.coins})',
                    'kind': kind, **ctx})
            if not title:
                title = f'Взлом: {target.title}'
            profile.coins -= price
            profile.save(update_fields=['coins'])
            hack = HackOrder.objects.create(customer=profile, target_site=target,
                                            title=title, description=description,
                                            reward=price, penalty=penalty,
                                            is_listed=True, status='open')
            MarketListing.objects.create(seller=profile, kind=kind, hack_order=hack,
                                         title=title, description=description, price=price)
        return redirect('market')
    preferred_kind = request.GET.get('kind', 'design')
    preferred_site_id = request.GET.get('site_id', '')
    return render(request, 'game/market_create.html', {
        'profile': profile, 'kind': preferred_kind,
        'preferred_site_id': preferred_site_id, **ctx})


@login_required
@require_POST
def market_cancel(request, listing_id):
    profile = request.user.game_profile
    listing = get_object_or_404(MarketListing, id=listing_id, seller=profile, is_active=True)
    if listing.kind == 'hack' and listing.hack_order:
        order = listing.hack_order
        if order.status == 'open':
            profile.coins += order.reward
            profile.save(update_fields=['coins'])
            order.is_listed = False
            order.status = 'failed'
            order.save()
    if listing.kind == 'design' and listing.design:
        listing.design.is_listed = False
        listing.design.save()
    listing.is_active = False
    listing.save()
    return JsonResponse({'ok': True})


@login_required
@require_POST
def market_buy(request, listing_id):
    buyer = request.user.game_profile
    listing = get_object_or_404(MarketListing, id=listing_id, is_active=True)
    if listing.seller_id == buyer.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя купить свой лот'})
    if listing.kind == 'hack' and listing.hack_order:
        order = listing.hack_order
        if order.status != 'open':
            return JsonResponse({'ok': False, 'error': 'Заказ уже взят или выполнен'})
        if order.customer_id == buyer.id:
            return JsonResponse({'ok': False, 'error': 'Нельзя взять свой заказ'})
        listing.is_active = False
        listing.save()
        order.is_listed = False
        order.hacker = buyer
        order.status = 'taken'
        order.save()
        success, msg = resolve_hack_order(order, buyer)
        return JsonResponse({'ok': True, 'result': 'success' if success else 'fail', 'message': msg})
    if buyer.coins < listing.price:
        return JsonResponse({'ok': False, 'error': 'Недостаточно монет'})
    if listing.kind == 'site' and listing.site:
        if listing.seller.sites.count() <= 1:
            listing.is_active = False
            listing.save()
            return JsonResponse({'ok': False, 'error': 'У продавца остался бы 0 сайтов — сделка отменена'})
    buyer.coins -= listing.price
    buyer.save(update_fields=['coins'])
    listing.seller.coins += listing.price
    listing.seller.save(update_fields=['coins'])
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
        notify(listing.seller, 'sale', f'Продан дизайн «{listing.design.title}»',
               f'Покупатель: {buyer.display_name}. +{listing.price} монет.', link='/works/')
        notify(buyer, 'purchase', f'Куплен дизайн «{listing.design.title}»',
               f'Применён к сайту «{buyer_site.title}».', link=f'/site/{buyer.id}/{buyer_site.id}/')
        log_world_event('sale', f'{buyer.display_name} купил дизайн «{listing.design.title}»')
        return JsonResponse({'ok': True, 'message': 'Дизайн куплен и применён к вашему текущему сайту'})
    if listing.kind == 'site' and listing.site:
        sold_site = listing.site
        seller = listing.seller
        was_current = sold_site.is_current
        sold_site.player = buyer
        sold_site.is_current = False
        sold_site.save()
        if was_current:
            new_current = seller.sites.first()
            if new_current:
                new_current.is_current = True
                new_current.save()
        if not buyer.sites.filter(is_current=True).exists():
            sold_site.is_current = True
            sold_site.save()
        notify(seller, 'sale', f'Продан сайт «{sold_site.title}»',
               f'Покупатель: {buyer.display_name}. +{listing.price} монет.', link='/servers/')
        notify(buyer, 'purchase', f'Куплен сайт «{sold_site.title}»',
               'Сайт добавлен в ваши серверы.', link='/servers/')
        log_world_event('sale', f'{buyer.display_name} купил сайт «{sold_site.title}»')
        return JsonResponse({'ok': True, 'message': 'Сайт куплен и добавлен в ваши серверы'})
    if listing.kind in ('marketing', 'law') and listing.service:
        notify(listing.seller, 'sale', f'Заказана услуга «{listing.service.title}»',
               f'Клиент: {buyer.display_name}. +{listing.price} монет.')
        notify(buyer, 'purchase', f'Заказана услуга «{listing.service.title}»',
               f'Исполнитель: {listing.seller.display_name}.')
        return JsonResponse({'ok': True, 'message': 'Услуга заказана'})
    return JsonResponse({'ok': True, 'message': 'Покупка выполнена'})


# ==================== DESIGNER ====================

@login_required
def designer_studio(request):
    profile = request.user.game_profile
    if profile.role != 'designer':
        return redirect('role_choose')
    return render(request, 'game/designer_studio.html', {
        'profile': profile,
        'designs': profile.designs.all().order_by('-created_at'),
    })


@csrf_exempt
@login_required
@require_POST
def design_save(request):
    profile = request.user.game_profile
    if profile.role != 'designer':
        return JsonResponse({'ok': False, 'error': 'Только для дизайнеров'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    design = Design.objects.create(
        author=profile,
        title=(payload.get('title') or 'Без названия')[:120],
        description=payload.get('description', ''),
        preview_html=sanitize_html(payload.get('preview_html', '')),
        style=payload.get('style', 'minimal'),
        quality=int(payload.get('quality', 5)),
        price=int(payload.get('price', 200)),
        is_listed=bool(payload.get('is_listed', False)),
    )
    return JsonResponse({'ok': True, 'design_id': design.id})


def design_preview(request, design_id):
    design = get_object_or_404(Design, id=design_id)
    profile = request.user.game_profile if request.user.is_authenticated else None
    allowed = design.is_listed or (profile is not None and (design.author_id == profile.id or design.is_sold))
    if not allowed and profile is not None:
        allowed = profile.legal_cases.filter(
            Q(original_design=design) | Q(stolen_design=design)
        ).exists()
    return render(request, 'game/design_preview.html', {'design': design, 'allowed': allowed})


def design_raw(request, design_id):
    design = get_object_or_404(Design, id=design_id)
    profile = request.user.game_profile if request.user.is_authenticated else None
    allowed = design.is_listed or (
        profile is not None and (design.author_id == profile.id or design.is_sold)
    )
    if not allowed and profile is not None:
        allowed = profile.legal_cases.filter(
            Q(original_design=design) | Q(stolen_design=design)
        ).exists()
    if not allowed:
        return HttpResponse('Доступ запрещён', status=403)
    resp = HttpResponse(design.preview_html, content_type='text/html; charset=utf-8')
    resp['X-Frame-Options'] = 'SAMEORIGIN'
    resp['Content-Security-Policy'] = "default-src 'none'; img-src * data:; style-src 'unsafe-inline' *; font-src * data:; script-src 'unsafe-inline'"
    return resp


# ==================== TOOLS ====================

@login_required
def tools_home(request):
    profile = request.user.game_profile
    return render(request, 'game/tools_home.html', {'profile': profile})


@login_required
def programmer_editor(request):
    profile = request.user.game_profile
    if profile.role != 'programmer':
        return redirect('role_choose')
    profile.ensure_site()
    site_id = request.GET.get('site_id')
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.site
    return render(request, 'game/programmer_ide.html', {
        'profile': profile, 'site': site,
        'my_sites': profile.sites.all().order_by('-is_current', '-created_at'),
    })


@login_required
def marketer_campaigns(request):
    profile = request.user.game_profile
    if profile.role != 'marketer':
        return redirect('role_choose')
    sites = PlayerSite.objects.select_related('player').all()[:200]
    return render(request, 'game/marketer_dashboard.html', {'profile': profile, 'sites': sites})


@csrf_exempt
@login_required
@require_POST
def marketer_campaign_create(request):
    profile = request.user.game_profile
    if profile.role != 'marketer':
        return JsonResponse({'ok': False, 'error': 'Только для маркетологов'}, status=403)
    target_id = request.POST.get('target_site')
    title = (request.POST.get('title') or 'Кампания').strip()[:120]
    try:
        budget = int(request.POST.get('budget', 50))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректный бюджет'})
    if budget < 10:
        return JsonResponse({'ok': False, 'error': 'Минимальный бюджет — 10'})
    if budget > profile.coins:
        return JsonResponse({'ok': False, 'error': 'Недостаточно монет'})
    target = get_object_or_404(PlayerSite, id=target_id)
    if target.player_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя рекламировать свой сайт'})
    boost = max(10, budget // 5)
    MarketingCampaign.objects.create(author=profile, target_site=target, title=title, budget=budget, boost=boost)
    profile.coins -= budget
    profile.save(update_fields=['coins'])
    target.traffic += boost
    target.save()
    target.refresh_level()
    notify(target.player, 'system', f'Рекламная кампания «{title}»',
           f'Маркетолог {profile.display_name} привёл +{boost} трафика.',
           link=f'/site/{target.player.id}/{target.id}/')
    return JsonResponse({'ok': True, 'boost': boost})


# ==================== LAWYER ====================

@login_required
def lawyer_cases(request):
    profile = request.user.game_profile
    if profile.role != 'lawyer':
        return redirect('role_choose')
    cases = profile.legal_cases.select_related(
        'original_design', 'stolen_design', 'original_design__author', 'stolen_design__author'
    ).order_by('-created_at')
    return render(request, 'game/lawyer_office.html', {'profile': profile, 'cases': cases})


@login_required
@require_POST
def lawyer_case_create(request):
    profile = request.user.game_profile
    if profile.role != 'lawyer':
        return redirect('lawyer_cases')
    original_id = request.POST.get('original_design')
    stolen_id = request.POST.get('stolen_design')
    if not original_id or not stolen_id or original_id == stolen_id:
        return redirect('lawyer_cases')
    orig = get_object_or_404(Design, id=original_id)
    stol = get_object_or_404(Design, id=stolen_id)
    fee = max(100, orig.price // 2 + stol.price // 3)
    deadline = timezone.now() + timedelta(days=7)
    LegalCase.objects.create(lawyer=profile, original_design=orig, stolen_design=stol,
                             status='open', fee=fee, deadline=deadline)
    return redirect('lawyer_cases')


@login_required
def lawyer_case_detail(request, case_id):
    profile = request.user.game_profile
    case = get_object_or_404(LegalCase, id=case_id, lawyer=profile)
    return render(request, 'game/lawyer_case_detail.html', {
        'profile': profile, 'case': case,
        'original_design': case.original_design,
        'stolen_design': case.stolen_design,
        'documents': case.documents or [],
    })


@login_required
@require_POST
def lawyer_case_action(request, case_id):
    profile = request.user.game_profile
    case = get_object_or_404(LegalCase, id=case_id, lawyer=profile)
    action = request.POST.get('action')
    if action == 'collect_evidence' and case.status == 'open':
        case.status = 'evidence'
        case.documents = (case.documents or []) + [{
            'type': 'evidence',
            'title': 'Собраны доказательства',
            'text': f'Сравнение дизайнов «{case.original_design.title}» и «{case.stolen_design.title}». Сходство: 87%.',
            'created_at': timezone.now().isoformat(),
        }]
        case.save()
        return redirect('lawyer_case_detail', case_id=case.id)
    if action == 'file_claim' and case.status == 'evidence':
        case.status = 'filed'
        case.documents = (case.documents or []) + [{
            'type': 'claim',
            'title': 'Исковое заявление',
            'text': f'В суд поступил иск от {profile.display_name} о защите авторских прав на дизайн «{case.original_design.title}». Требуется компенсация {case.fee} монет.',
            'created_at': timezone.now().isoformat(),
        }]
        case.save()
        return redirect('lawyer_case_detail', case_id=case.id)
    if action == 'win' and case.status == 'filed':
        case.status = 'won'
        profile.coins += case.fee
        profile.save(update_fields=['coins'])
        apply_rep(profile, 3, f'Выиграно дело #{case.id}')
        add_role_xp(profile, 30, 'lawyer_win')
        case.save()
        notify(case.stolen_design.author, 'law', f'Дело #{case.id} проиграно',
               f'Ваш дизайн «{case.stolen_design.title}» признан копией.', link='/works/')
        notify(profile, 'law', f'Дело #{case.id} выиграно', f'Гонорар {case.fee} монет, +3 репутации.')
        check_achievements(profile)
        return redirect('lawyer_cases')
    if action == 'lose' and case.status == 'filed':
        case.status = 'lost'
        apply_rep(profile, -1, f'Проиграно дело #{case.id}')
        case.save()
        notify(profile, 'law', f'Дело #{case.id} проиграно', 'Репутация −1.')
        return redirect('lawyer_cases')
    return redirect('lawyer_case_detail', case_id=case.id)


# ==================== HACKER ====================

@login_required
def hacker_orders(request):
    profile = request.user.game_profile
    if profile.role != 'hacker':
        return redirect('role_choose')
    return render(request, 'game/hacker_terminal.html', {'profile': profile})


@login_required
@require_POST
def hacker_take(request, order_id):
    profile = request.user.game_profile
    if profile.role != 'hacker':
        return redirect('hacker_orders')
    order = get_object_or_404(HackOrder, id=order_id, status='open')
    order.hacker = profile
    order.status = 'taken'
    order.is_listed = False
    order.save()
    MarketListing.objects.filter(hack_order=order, is_active=True).update(is_active=False)
    return redirect('hacker_orders')


@login_required
@require_POST
def hacker_execute(request, order_id):
    profile = request.user.game_profile
    order = get_object_or_404(HackOrder, id=order_id, hacker=profile, status='taken')
    result = request.POST.get('result')
    if result == 'done':
        success, _ = resolve_hack_order(order, profile)
        if not success:
            return redirect('hacker_orders')
    else:
        order.status = 'failed'
        order.save()
        profile.coins = max(0, profile.coins - order.penalty)
        profile.save(update_fields=['coins'])
        apply_rep(profile, -1, f'Провал заказа #{order.id}')
        customer = order.customer
        customer.coins += order.reward + order.penalty
        customer.save(update_fields=['coins'])
        HackLog.objects.create(hacker=profile, target_site=order.target_site, order=order,
                               success=False, penalty=order.penalty)
        notify(customer, 'hack', f'Заказ #{order.id} провален',
               f'Возврат {order.reward} + штраф {order.penalty} монет.')
    return redirect('hacker_orders')


@csrf_exempt
@login_required
@require_POST
def api_designer_save(request):
    profile = request.user.game_profile
    if profile.role != 'designer':
        return JsonResponse({'ok': False, 'error': 'Только для дизайнеров'}, status=403)
    max_designs = profile.subscription_limit('max_designs') or 3
    if profile.designs.count() >= max_designs:
        return JsonResponse({'ok': False, 'error': f'Лимит вашей подписки ({profile.effective_tier()}): {max_designs} дизайн(ов)'})
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    html = sanitize_html(payload.get('preview_html', ''))
    if not html.strip():
        return JsonResponse({'ok': False, 'error': 'Пустой макет'}, status=400)
    if len(html) > 200000:
        return JsonResponse({'ok': False, 'error': 'Слишком большой макет (>200 КБ)'}, status=400)
    try:
        quality = int(payload.get('quality', 5))
    except (ValueError, TypeError):
        quality = 5
    try:
        price = int(payload.get('price', 200))
    except (ValueError, TypeError):
        price = 200
    design = Design.objects.create(
        author=profile,
        title=(payload.get('title') or 'Без названия')[:120],
        description=payload.get('description', ''),
        preview_html=html,
        style=payload.get('style', 'minimal'),
        quality=max(1, min(9, quality)),
        price=max(10, price),
        is_listed=bool(payload.get('is_listed', False)),
    )
    add_role_xp(profile, 10, 'design_save')
    check_achievements(profile)
    return JsonResponse({'ok': True, 'id': design.id})


@csrf_exempt
@login_required
@require_POST
def api_programmer_save(request):
    profile = request.user.game_profile
    if profile.role != 'programmer':
        return JsonResponse({'ok': False, 'error': 'Только для программистов'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    html = payload.get('html', '')
    if not html.strip():
        return JsonResponse({'ok': False, 'error': 'Код пустой'}, status=400)
    if len(html) > 500000:
        return JsonResponse({'ok': False, 'error': 'Код слишком большой (>500 КБ)'}, status=400)
    site_id = payload.get('site_id')
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    site.full_html = html
    site.save()
    return JsonResponse({'ok': True, 'site_id': site.id})


@csrf_exempt
@login_required
@require_POST
def api_programmer_create_site(request):
    profile = request.user.game_profile
    if profile.role != 'programmer':
        return JsonResponse({'ok': False, 'error': 'Только для программистов'}, status=403)
    if profile.coins < NEW_SITE_COST:
        return JsonResponse({'ok': False, 'error': f'Нужно {NEW_SITE_COST} монет'})
    max_sites = profile.subscription_limit('max_sites') or 1
    if profile.sites.count() >= max_sites:
        return JsonResponse({'ok': False, 'error': f'Лимит вашей подписки ({profile.effective_tier()}): {max_sites} сайт(ов)'})
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    title = (payload.get('title') or 'Новый сайт').strip()[:120]
    profile.coins -= NEW_SITE_COST
    profile.save(update_fields=['coins'])
    site = PlayerSite.objects.create(player=profile, title=title, full_html=payload.get('html', ''))
    return JsonResponse({'ok': True, 'site_id': site.id})


@login_required
def api_programmer_designs(request):
    profile = request.user.game_profile
    if profile.role != 'programmer':
        return JsonResponse({'ok': False, 'error': 'Только для программистов'}, status=403)
    designs = Design.objects.filter(Q(author=profile) | Q(is_listed=True)).select_related('author').order_by('-created_at')[:200]
    out = [{'id': d.id, 'title': d.title, 'html': d.preview_html} for d in designs]
    return JsonResponse({'ok': True, 'designs': out})


@csrf_exempt
@login_required
@require_POST
def api_marketer_campaign(request):
    profile = request.user.game_profile
    if profile.role != 'marketer':
        return JsonResponse({'ok': False, 'error': 'Только для маркетологов'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    site_id = payload.get('site_id')
    title = (payload.get('title') or 'Кампания')[:120]
    try:
        budget = int(payload.get('budget', 0))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректный бюджет'})
    if budget < 10:
        return JsonResponse({'ok': False, 'error': 'Минимальный бюджет — 10 монет'})
    if budget > profile.coins:
        return JsonResponse({'ok': False, 'error': f'Недостаточно монет (у вас {profile.coins})'})
    target = PlayerSite.objects.filter(id=site_id).first()
    if not target:
        return JsonResponse({'ok': False, 'error': 'Сайт не найден'}, status=404)
    if target.player_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя рекламировать свой сайт'})
    boost = max(10, budget // 5)
    try:
        rl = profile.role_level
        boost = int(boost * (1 + rl.perk_marketer_boost * 0.05))
    except RoleLevel.DoesNotExist:
        pass
    MarketingCampaign.objects.create(author=profile, target_site=target, title=title, budget=budget, boost=boost)
    profile.coins -= budget
    profile.save(update_fields=['coins'])
    target.traffic += boost
    target.save()
    target.refresh_level()
    add_role_xp(profile, 15, 'campaign')
    notify(target.player, 'system', f'Рекламная кампания «{title}»',
           f'Маркетолог {profile.display_name} привёл +{boost} трафика.',
           link=f'/site/{target.player.id}/{target.id}/')
    return JsonResponse({'ok': True, 'boost': boost})


@csrf_exempt
@login_required
@require_POST
def api_hacker_cmd(request):
    profile = request.user.game_profile
    if profile.role != 'hacker':
        return JsonResponse({'output': 'Доступ только для хакеров.'})
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'error': 'Bad json'}, status=400)
    cmd = (payload.get('command') or '').strip()
    if not cmd:
        return JsonResponse({'output': ''})
    parts = cmd.split()
    op = parts[0].lower()
    if op == 'help':
        return JsonResponse({'output': (
            'Доступные команды:\n'
            '  help             — этот список\n'
            '  balance          — монеты и репутация\n'
            '  list             — открытые заказы на взлом\n'
            '  status           — мои взятые заказы\n'
            '  logs             — история взломов\n'
            '  hack <order_id>  — взять заказ; повторить для выполнения\n'
            '  clear            — очистить экран'
        )})
    if op == 'balance':
        return JsonResponse({'output': f"Монеты: {profile.coins} | Репутация: {profile.reputation}"})
    if op == 'logs':
        logs = profile.hack_logs.select_related('target_site').order_by('-created_at')[:20]
        if not logs:
            return JsonResponse({'output': 'Взломов ещё не было.'})
        lines = []
        for l in logs:
            mark = '✅' if l.success else '❌'
            lines.append(f"{mark} цель {l.target_site.title} · шанс {int(l.chance*100)}% · {l.created_at.strftime('%d.%m %H:%M')}")
        return JsonResponse({'output': '\n'.join(lines)})
    if op == 'list':
        orders = HackOrder.objects.filter(is_listed=True, status='open').select_related('target_site__player')[:20]
        if not orders:
            return JsonResponse({'output': 'Открытых заказов нет.'})
        lines = [
            f"#{o.id} · {o.title} · цель: {o.target_site.player.display_name} "
            f"· защита: {o.target_site.effective_defense()} · награда: {o.reward} · штраф: {o.penalty}"
            for o in orders
        ]
        return JsonResponse({'output': '\n'.join(lines)})
    if op == 'status':
        orders = HackOrder.objects.filter(hacker=profile).select_related('target_site__player').order_by('-created_at')[:20]
        if not orders:
            return JsonResponse({'output': 'Вы не брали заказов.'})
        lines = [f"#{o.id} · {o.title} · {o.get_status_display()} · награда {o.reward}" for o in orders]
        return JsonResponse({'output': '\n'.join(lines)})
    if op == 'hack':
        if len(parts) < 2 or not parts[1].isdigit():
            return JsonResponse({'output': 'Использование: hack <order_id>'})
        oid = int(parts[1])
        order = HackOrder.objects.select_related('target_site__player').filter(id=oid).first()
        if not order:
            return JsonResponse({'output': f'Заказ #{oid} не найден.'})
        if order.target_site.player_id == profile.id:
            return JsonResponse({'output': 'Нельзя взломать свой сайт.'})
        if order.status == 'done':
            return JsonResponse({'output': f'Заказ #{oid} уже выполнен.'})
        if order.status == 'failed':
            return JsonResponse({'output': f'Заказ #{oid} уже провален.'})
        if order.status == 'open':
            if not order.is_listed:
                return JsonResponse({'output': f'Заказ #{oid} не выставлен на рынок.'})
            order.hacker = profile
            order.status = 'taken'
            order.is_listed = False
            order.save()
            MarketListing.objects.filter(hack_order=order, is_active=True).update(is_active=False)
            return JsonResponse({'output': f"Заказ #{oid} взят. Повторите «hack {oid}» для выполнения."})
        if order.status == 'taken':
            if order.hacker_id != profile.id:
                return JsonResponse({'output': f'Заказ #{oid} уже взят другим хакером.'})
            success, msg = resolve_hack_order(order, profile)
            return JsonResponse({'output': msg})
        return JsonResponse({'output': 'Неизвестное состояние заказа.'})
    return JsonResponse({'output': f"Неизвестная команда: {op}. Введите help."})


@login_required
def api_lawyer_scan(request):
    profile = request.user.game_profile
    if profile.role != 'lawyer':
        return JsonResponse({'ok': False, 'error': 'Только для юристов'}, status=403)
    designs = list(Design.objects.select_related('author').all()[:300])
    groups = {}
    for d in designs:
        groups.setdefault(d.style_hash(), []).append(d)
    existing = {(c.original_design_id, c.stolen_design_id) for c in profile.legal_cases.all()}
    found = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a.author_id == b.author_id:
                    continue
                if a.created_at <= b.created_at:
                    orig, stol = a, b
                else:
                    orig, stol = b, a
                found.append({
                    'original': {'id': orig.id, 'title': orig.title, 'author': orig.author.display_name},
                    'stolen': {'id': stol.id, 'title': stol.title, 'author': stol.author.display_name},
                    'hash': key, 'already': (orig.id, stol.id) in existing,
                })
                if len(found) >= 30:
                    break
            if len(found) >= 30:
                break
        if len(found) >= 30:
            break
    return JsonResponse({'ok': True, 'cases': found})


@csrf_exempt
@login_required
@require_POST
def api_lawyer_file_case(request):
    profile = request.user.game_profile
    if profile.role != 'lawyer':
        return JsonResponse({'ok': False, 'error': 'Только для юристов'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'}, status=400)
    orig_id = payload.get('original_id')
    stol_id = payload.get('stolen_id')
    if not orig_id or not stol_id or orig_id == stol_id:
        return JsonResponse({'ok': False, 'error': 'Некорректные id'}, status=400)
    orig = Design.objects.filter(id=orig_id).first()
    stol = Design.objects.filter(id=stol_id).first()
    if not orig or not stol:
        return JsonResponse({'ok': False, 'error': 'Дизайн не найден'}, status=404)
    if orig.author_id == profile.id or stol.author_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя подать дело на свой дизайн'})
    if orig.author_id == stol.author_id:
        return JsonResponse({'ok': False, 'error': 'Оба дизайна принадлежат одному автору'})
    if profile.legal_cases.filter(original_design=orig, stolen_design=stol).exists():
        return JsonResponse({'ok': False, 'error': 'Такое дело уже есть'})
    fee = max(100, orig.price // 2 + stol.price // 3)
    deadline = timezone.now() + timedelta(days=7)
    case = LegalCase.objects.create(lawyer=profile, original_design=orig, stolen_design=stol,
                                    status='open', fee=fee, deadline=deadline)
    return JsonResponse({'ok': True, 'case_id': case.id})


# ==================== NOTIFICATIONS ====================

@login_required
def notifications_list(request):
    profile = request.user.game_profile
    items = profile.notifications.all()[:50]
    return render(request, 'game/notifications.html', {'profile': profile, 'notifications': items})


@csrf_exempt
@login_required
@require_POST
def notifications_mark_read(request):
    profile = request.user.game_profile
    profile.notifications.filter(is_read=False).update(is_read=True)
    return JsonResponse({'ok': True})


@csrf_exempt
@login_required
@require_POST
def notifications_mark_one(request, notif_id):
    profile = request.user.game_profile
    notif = get_object_or_404(Notification, id=notif_id, profile=profile)
    notif.is_read = True
    notif.save(update_fields=['is_read'])
    return JsonResponse({'ok': True})


# ==================== PROFILE ====================

@login_required
def profile_view(request):
    resolve_ended_wars()
    finish_ended_auctions()
    resolve_ended_rentals()
    profile = request.user.game_profile
    profile.ensure_site()
    apply_income(profile)
    profile.refresh_from_db()
    check_achievements(profile)
    rep_logs = profile.rep_logs.all()[:20]
    sites = profile.sites.all().order_by('-is_current', '-traffic')
    designs = profile.designs.all().order_by('-created_at')[:12]
    member = profile.alliances.select_related('alliance').first()
    alliance = member.alliance if member else None
    total_traffic = sum(s.traffic for s in sites)
    total_designs = profile.designs.count()
    total_cases = profile.legal_cases.count()
    total_listings = profile.listings.filter(is_active=True).count()
    tier = profile.effective_tier()
    limits = {
        'tier': tier,
        'max_sites': profile.subscription_limit('max_sites'),
        'max_designs': profile.subscription_limit('max_designs'),
        'bot_mult': profile.subscription_limit('bot_mult'),
    }
    days = 14
    today = timezone.now().date()
    start = today - timedelta(days=days - 1)
    daily = (TrafficLog.objects.filter(site__player=profile, date__gte=start)
             .values('date').annotate(traffic=Sum('traffic'), income=Sum('income_earned'), bots=Sum('bots_gained'))
             .order_by('date'))
    by_date = {d['date']: d for d in daily}
    activity_chart = []
    income_14d = 0
    bots_14d = 0
    for i in range(days):
        day = start + timedelta(days=i)
        d = by_date.get(day, {})
        t = d.get('traffic') or 0
        inc = d.get('income') or 0
        b = d.get('bots') or 0
        income_14d += inc
        bots_14d += b
        activity_chart.append({'date': day.strftime('%d.%m'), 'traffic': t, 'income': inc, 'bots': b})
    max_traffic = max([c['traffic'] for c in activity_chart], default=1) or 1
    max_income = max([c['income'] for c in activity_chart], default=1) or 1
    max_bots = max([c['bots'] for c in activity_chart], default=1) or 1
    for c in activity_chart:
        c['traffic_pct'] = max(4, int((c['traffic'] / max_traffic) * 100))
        c['income_pct'] = max(4, int((c['income'] / max_income) * 100))
        c['bots_pct'] = max(4, int((c['bots'] / max_bots) * 100))
    sub_plans = []
    for tier_key, info in SUBSCRIPTION_PRICES.items():
        lim = SUBSCRIPTION_LIMITS[tier_key]
        sub_plans.append({
            'key': tier_key, 'name': tier_key.capitalize(),
            'coins': info['coins'], 'days': info['days'],
            'max_sites': lim['max_sites'], 'max_designs': lim['max_designs'],
            'bot_mult': lim['bot_mult'],
            'is_current': tier == tier_key,
            'is_downgrade': TIER_ORDER[tier_key] < TIER_ORDER[tier],
        })
    can_change_role, remaining = profile.can_change_role()
    cooldown_hours = (int(remaining.total_seconds() // 3600) + 1) if remaining else 0
    rl, _ = RoleLevel.objects.get_or_create(profile=profile)
    return render(request, 'game/profile.html', {
        'profile': profile, 'rep_logs': rep_logs, 'sites': sites, 'designs': designs,
        'alliance': alliance, 'total_traffic': total_traffic, 'total_designs': total_designs,
        'total_cases': total_cases, 'total_listings': total_listings, 'limits': limits,
        'activity_chart': activity_chart, 'income_14d': income_14d, 'bots_14d': bots_14d,
        'sub_plans': sub_plans, 'can_change_role': can_change_role,
        'role_cooldown_hours': cooldown_hours, 'role_level': rl,
    })


# ==================== ALLIANCES ====================

@login_required
def alliances_list(request):
    resolve_ended_wars()
    profile = request.user.game_profile
    alliances = list(Alliance.objects.select_related('leader').order_by('-created_at'))
    for a in alliances:
        a.rating = a.total_traffic()
    alliances.sort(key=lambda x: -(x.rating or 0))
    member = profile.alliances.select_related('alliance').first()
    my_alliance = member.alliance if member else None
    active_wars = list(AllianceWar.objects.filter(status='active').select_related('alliance_a', 'alliance_b'))
    war_by_alliance = {}
    for w in active_wars:
        war_by_alliance[w.alliance_a_id] = w
        war_by_alliance[w.alliance_b_id] = w
    return render(request, 'game/alliances.html', {
        'profile': profile, 'alliances': alliances,
        'my_alliance': my_alliance, 'war_by_alliance': war_by_alliance,
    })


@login_required
def alliances_create(request):
    profile = request.user.game_profile
    if profile.alliances.exists():
        return redirect('alliances_list')
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()[:60]
        tag = (request.POST.get('tag') or '').strip()[:8].upper()
        description = (request.POST.get('description') or '').strip()
        error = None
        if not name:
            error = 'Введите название'
        elif Alliance.objects.filter(name__iexact=name).exists():
            error = 'Такое имя уже занято'
        if error:
            alliances = list(Alliance.objects.select_related('leader').order_by('-created_at'))
            for a in alliances:
                a.rating = a.total_traffic()
            alliances.sort(key=lambda x: -(x.rating or 0))
            return render(request, 'game/alliances.html', {
                'profile': profile, 'alliances': alliances,
                'my_alliance': None, 'error': error,
            })
        alliance = Alliance.objects.create(name=name, tag=tag, description=description, leader=profile)
        AllianceMember.objects.create(alliance=alliance, profile=profile, role='leader')
        log_world_event('alliance', f'Создан альянс «{alliance.name}»', link=f'/alliances/{alliance.id}/')
        return redirect('alliance_detail', alliance_id=alliance.id)
    return redirect('alliances_list')


@login_required
def alliance_detail(request, alliance_id):
    resolve_ended_wars()
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    members = alliance.members.all().select_related('profile').order_by('-role', '-joined_at')
    is_member = members.filter(profile=profile).exists()
    is_leader = (alliance.leader_id == profile.id)
    my_member = profile.alliances.select_related('alliance').first()
    my_alliance = my_member.alliance if my_member else None
    my_role = my_member.role if my_member else None
    active_wars = list(AllianceWar.objects.filter(
        Q(alliance_a=alliance) | Q(alliance_b=alliance), status='active'
    ).select_related('alliance_a', 'alliance_b').order_by('-started_at'))
    finished_wars = list(AllianceWar.objects.filter(
        Q(alliance_a=alliance) | Q(alliance_b=alliance)
    ).exclude(status='active').select_related('alliance_a', 'alliance_b').order_by('-ends_at')[:10])
    can_declare_war = False
    war_block_reason = ''
    if not my_role or my_role != 'leader':
        war_block_reason = 'Только лидер альянса может объявлять войну'
    elif not my_alliance:
        war_block_reason = 'Вы не в альянсе'
    elif my_alliance.id == alliance.id:
        war_block_reason = 'Нельзя объявить войну самому себе'
    else:
        existing = AllianceWar.objects.filter(
            Q(alliance_a=my_alliance) | Q(alliance_b=my_alliance) |
            Q(alliance_a=alliance) | Q(alliance_b=alliance),
            status='active',
        ).exists()
        if existing:
            war_block_reason = 'Один из альянсов уже участвует в активной войне'
        else:
            can_declare_war = True
    treaties = AllianceTreaty.objects.filter(
        Q(alliance_a=alliance) | Q(alliance_b=alliance),
        status__in=['pending', 'active']
    ).select_related('alliance_a', 'alliance_b').order_by('-created_at')[:10]
    return render(request, 'game/alliance_detail.html', {
        'alliance': alliance, 'members': members,
        'is_member': is_member, 'is_leader': is_leader, 'profile': profile,
        'alliance_rating': alliance.total_traffic(),
        'active_wars': active_wars, 'finished_wars': finished_wars,
        'can_declare_war': can_declare_war, 'war_block_reason': war_block_reason,
        'my_alliance': my_alliance, 'treaties': treaties,
    })


@login_required
@require_POST
def alliance_join(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if profile.alliances.exists():
        return JsonResponse({'ok': False, 'error': 'Вы уже состоите в альянсе'})
    if alliance.members.count() >= alliance.max_members:
        return JsonResponse({'ok': False, 'error': 'Альянс заполнен'})
    AllianceMember.objects.create(alliance=alliance, profile=profile, role='member')
    log_world_event('alliance', f'{profile.display_name} вступил в альянс «{alliance.name}»',
                    link=f'/alliances/{alliance.id}/')
    check_achievements(profile)
    return JsonResponse({'ok': True})


@login_required
@require_POST
def alliance_leave(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    member = alliance.members.filter(profile=profile).first()
    if not member:
        return JsonResponse({'ok': False, 'error': 'Вы не в альянсе'})
    if alliance.leader_id == profile.id:
        alliance.delete()
        return JsonResponse({'ok': True, 'disbanded': True})
    member.delete()
    return JsonResponse({'ok': True})


@login_required
@require_POST
def alliance_war_declare(request, alliance_id):
    profile = request.user.game_profile
    target = get_object_or_404(Alliance, id=alliance_id)
    my_member = profile.alliances.select_related('alliance').first()
    if not my_member or my_member.role != 'leader':
        return JsonResponse({'ok': False, 'error': 'Только лидер альянса может объявить войну'}, status=403)
    my_alliance = my_member.alliance
    if my_alliance.id == target.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя объявить войну самому себе'})
    now = timezone.now()
    existing = AllianceWar.objects.filter(
        Q(alliance_a=my_alliance) | Q(alliance_b=my_alliance) |
        Q(alliance_a=target) | Q(alliance_b=target),
        status='active',
    ).exists()
    if existing:
        return JsonResponse({'ok': False, 'error': 'Один из альянсов уже участвует в активной войне'})
    duration = timedelta(days=3)
    war = AllianceWar.objects.create(
        alliance_a=my_alliance, alliance_b=target, declared_by=profile,
        ends_at=now + duration,
        start_traffic_a=my_alliance.total_traffic(),
        start_traffic_b=target.total_traffic(),
    )
    for m in my_alliance.members.all():
        notify(m.profile, 'system', f'Ваш альянс объявил войну {target.name}',
               f'Война #{war.id}. Наберите больше трафика до {war.ends_at.strftime("%d.%m %H:%M")}.',
               link=f'/alliances/{my_alliance.id}/')
    for m in target.members.all():
        notify(m.profile, 'system', f'Альянс {my_alliance.name} объявил вам войну!',
               f'Война #{war.id}. Наберите больше трафика до {war.ends_at.strftime("%d.%m %H:%M")}.',
               link=f'/alliances/{target.id}/')
    log_world_event('war', f'Альянс {my_alliance.name} объявил войну {target.name}',
                    link=f'/alliances/{alliance_id}/')
    return JsonResponse({'ok': True, 'war_id': war.id})


# ==================== AUCTIONS ====================

@login_required
def auctions_list(request):
    finish_ended_auctions()
    profile = request.user.game_profile
    auctions = Auction.objects.filter(is_active=True).select_related(
        'listing', 'seller', 'current_bidder', 'listing__design', 'listing__site',
        'listing__design__author', 'listing__site__player'
    ).order_by('ends_at')
    my_listings = profile.listings.filter(is_active=True, is_auction=False).order_by('-created_at')
    return render(request, 'game/auctions.html', {
        'profile': profile, 'auctions': auctions, 'my_listings': my_listings,
    })


@login_required
@require_POST
def auction_create(request):
    profile = request.user.game_profile
    listing_id = request.POST.get('listing_id')
    listing = get_object_or_404(MarketListing, id=listing_id, seller=profile, is_active=True)
    if listing.is_auction:
        return JsonResponse({'ok': False, 'error': 'Лот уже на аукционе'})
    try:
        start_price = int(request.POST.get('start_price', 10))
    except (ValueError, TypeError):
        start_price = 10
    try:
        duration_hours = int(request.POST.get('duration_hours', 24))
    except (ValueError, TypeError):
        duration_hours = 24
    duration_hours = max(1, min(72, duration_hours))
    if start_price < 1:
        start_price = 1
    auction = Auction.objects.create(
        listing=listing, seller=profile,
        start_price=start_price, current_bid=0,
        ends_at=timezone.now() + timedelta(hours=duration_hours),
    )
    listing.is_auction = True
    listing.price = start_price
    listing.save()
    log_world_event('auction', f'Аукцион: «{listing.title}» (старт {start_price}, {duration_hours}ч)',
                    link='/auctions/')
    return redirect('auction_detail', auction_id=auction.id)


@login_required
def auction_detail(request, auction_id):
    finish_ended_auctions()
    profile = request.user.game_profile
    auction = get_object_or_404(Auction.objects.select_related(
        'listing', 'listing__design', 'listing__site', 'listing__design__author', 'listing__site__player'
    ), id=auction_id)
    bids = auction.bids.select_related('bidder').order_by('-amount', '-created_at')[:20]
    min_bid = auction.current_bid + max(1, auction.start_price // 10) if auction.current_bid else auction.start_price
    return render(request, 'game/auction_detail.html', {
        'profile': profile, 'auction': auction, 'bids': bids, 'min_bid': min_bid,
    })


@login_required
@require_POST
def auction_bid(request, auction_id):
    profile = request.user.game_profile
    auction = get_object_or_404(Auction, id=auction_id, is_active=True)
    if auction.ends_at <= timezone.now():
        return JsonResponse({'ok': False, 'error': 'Аукцион завершён'})
    if auction.seller_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя делать ставку на свой лот'})
    try:
        amount = int(request.POST.get('amount', 0))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректная сумма'})
    min_bid = auction.current_bid + max(1, auction.start_price // 10) if auction.current_bid else auction.start_price
    if amount < min_bid:
        return JsonResponse({'ok': False, 'error': f'Минимальная ставка: {min_bid}'})
    if profile.coins < amount:
        return JsonResponse({'ok': False, 'error': f'Недостаточно монет (у вас {profile.coins})'})
    if auction.current_bidder and auction.current_bid > 0:
        auction.current_bidder.coins += auction.current_bid
        auction.current_bidder.save(update_fields=['coins'])
        notify(auction.current_bidder, 'system', f'Вашу ставку перебили на «{auction.listing.title}»',
               f'Новая ставка: {amount}.')
    profile.coins -= amount
    profile.save(update_fields=['coins'])
    auction.current_bid = amount
    auction.current_bidder = profile
    auction.save()
    AuctionBid.objects.create(auction=auction, bidder=profile, amount=amount)
    if auction.ends_at - timezone.now() < timedelta(minutes=5):
        auction.ends_at = auction.ends_at + timedelta(minutes=5)
        auction.save(update_fields=['ends_at'])
    return JsonResponse({'ok': True, 'message': f'Ставка {amount} принята'})


# ==================== SITE ORDERS ====================

@login_required
def site_orders_list(request):
    profile = request.user.game_profile
    status_filter = request.GET.get('status', 'all')
    search = (request.GET.get('search') or '').strip()

    open_qs = SiteOrder.objects.filter(status='open').select_related('customer').order_by('-created_at')
    if search:
        open_qs = open_qs.filter(Q(title__icontains=search) | Q(description__icontains=search))

    my_orders = SiteOrder.objects.filter(
        Q(customer=profile) | Q(programmer=profile)
    ).select_related('customer', 'programmer').order_by('-created_at')[:50]

    if status_filter == 'mine':
        open_qs = SiteOrder.objects.none()

    my_completed = SiteOrder.objects.filter(programmer=profile, status='done')
    my_created_done = SiteOrder.objects.filter(customer=profile, status='done')
    stats = {
        'completed': my_completed.count(),
        'earned': my_completed.aggregate(s=Sum('budget'))['s'] or 0,
        'created': SiteOrder.objects.filter(customer=profile).count(),
        'spent': my_created_done.aggregate(s=Sum('budget'))['s'] or 0,
        'active_as_programmer': SiteOrder.objects.filter(programmer=profile, status='taken').count(),
        'active_as_customer': SiteOrder.objects.filter(customer=profile, status__in=['open', 'taken']).count(),
    }

    return render(request, 'game/site_orders.html', {
        'profile': profile,
        'open_orders': open_qs,
        'my_orders': my_orders,
        'stats': stats,
        'status_filter': status_filter,
        'search': search,
    })


@login_required
@require_POST
def site_order_create(request):
    profile = request.user.game_profile
    title = (request.POST.get('title') or '').strip()[:160]
    description = (request.POST.get('description') or '').strip()
    try:
        budget = int(request.POST.get('budget', 500))
    except (ValueError, TypeError):
        budget = 500
    if not title:
        return JsonResponse({'ok': False, 'error': 'Введите название'})
    if budget < 50:
        return JsonResponse({'ok': False, 'error': 'Минимальный бюджет — 50'})
    if profile.coins < budget:
        return JsonResponse({'ok': False, 'error': f'Недостаточно монет (у вас {profile.coins})'})
    deadline_days = int(request.POST.get('deadline_days', 7))
    deadline_days = max(1, min(30, deadline_days))
    profile.coins -= budget
    profile.save(update_fields=['coins'])
    SiteOrder.objects.create(
        customer=profile, title=title, description=description,
        budget=budget, deadline=timezone.now() + timedelta(days=deadline_days),
    )
    log_world_event('order', f'Заказ на разработку: «{title}» ({budget} монет)', link='/orders/')
    return redirect('site_orders_list')


@login_required
@require_POST
def site_order_take(request, order_id):
    profile = request.user.game_profile
    if profile.role != 'programmer':
        return JsonResponse({'ok': False, 'error': 'Только программисты могут брать заказы'})
    order = get_object_or_404(SiteOrder, id=order_id, status='open')
    if order.customer_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя взять свой заказ'})
    order.programmer = profile
    order.status = 'taken'
    order.save()
    notify(order.customer, 'system', f'Ваш заказ «{order.title}» взят',
           f'Программист: {profile.display_name}.')
    return JsonResponse({'ok': True})


@login_required
@require_POST
def site_order_submit(request, order_id):
    profile = request.user.game_profile
    order = get_object_or_404(SiteOrder, id=order_id, programmer=profile, status='taken')
    html = request.POST.get('result_html', '')
    if not html.strip():
        return JsonResponse({'ok': False, 'error': 'Нет HTML'})
    order.result_html = html
    order.status = 'submitted'
    order.save()
    notify(order.customer, 'system', f'Заказ «{order.title}» сдан',
           'Проверьте результат и примите работу.')
    return JsonResponse({'ok': True})


@login_required
@require_POST
def site_order_accept(request, order_id):
    profile = request.user.game_profile
    order = get_object_or_404(SiteOrder, id=order_id, customer=profile, status='submitted')
    site = PlayerSite.objects.create(
        player=order.programmer, title=order.title,
        full_html=order.result_html, is_current=False,
    )
    order.programmer.coins += order.budget
    order.programmer.save(update_fields=['coins'])
    apply_rep(order.programmer, 2, f'Выполнен заказ #{order.id}')
    add_role_xp(order.programmer, 30, 'order_done')
    order.status = 'done'
    order.save()
    notify(order.programmer, 'system', f'Заказ «{order.title}» принят',
           f'+{order.budget} монет, +2 репутации. Сайт добавлен в ваши серверы.')
    return JsonResponse({'ok': True})


@login_required
@require_POST
def site_order_cancel(request, order_id):
    profile = request.user.game_profile
    order = get_object_or_404(SiteOrder, id=order_id, customer=profile, status__in=['open', 'taken'])
    if order.status == 'open':
        profile.coins += order.budget
        profile.save(update_fields=['coins'])
    order.status = 'cancelled'
    order.save()
    return JsonResponse({'ok': True})


# ==================== RENTALS ====================

@login_required
def rentals_list(request):
    resolve_ended_rentals()
    profile = request.user.game_profile
    my_sites = profile.sites.filter(is_rented_out=False).order_by('-is_current')
    my_rentals_out = SiteRental.objects.filter(landlord=profile).select_related('site', 'tenant').order_by('-started_at')
    my_rentals_in = SiteRental.objects.filter(tenant=profile).select_related('site', 'landlord').order_by('-started_at')
    market = SiteRental.objects.filter(is_active=True, tenant__isnull=True).select_related(
        'site', 'landlord', 'site__player'
    ).order_by('-started_at')

    sort = request.GET.get('sort', 'new')
    if sort == 'price_asc':
        market = market.order_by('price_per_day')
    elif sort == 'price_desc':
        market = market.order_by('-price_per_day')
    elif sort == 'popular':
        market = market.order_by('-site__traffic')

    stats = {
        'total_earned': my_rentals_out.aggregate(s=Sum('total_paid'))['s'] or 0,
        'total_spent': my_rentals_in.aggregate(s=Sum('total_paid'))['s'] or 0,
        'active_out': my_rentals_out.filter(is_active=True).count(),
        'active_in': my_rentals_in.filter(is_active=True).count(),
        'total_out': my_rentals_out.count(),
        'total_in': my_rentals_in.count(),
    }

    return render(request, 'game/rentals.html', {
        'profile': profile, 'my_sites': my_sites,
        'my_rentals_out': my_rentals_out, 'my_rentals_in': my_rentals_in,
        'market': market, 'stats': stats, 'sort': sort,
    })


@login_required
@require_POST
def rental_create(request):
    profile = request.user.game_profile
    site_id = request.POST.get('site_id')
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    if site.is_rented_out:
        return JsonResponse({'ok': False, 'error': 'Сайт уже сдан в аренду'})
    try:
        price_per_day = int(request.POST.get('price_per_day', 50))
    except (ValueError, TypeError):
        price_per_day = 50
    days = int(request.POST.get('days', 3))
    days = max(1, min(30, days))
    if price_per_day < 1:
        price_per_day = 1
    rental = SiteRental.objects.create(
        site=site, landlord=profile,
        price_per_day=price_per_day,
        ends_at=timezone.now() + timedelta(days=days),
    )
    site.is_rented_out = True
    site.save(update_fields=['is_rented_out'])
    log_world_event('rental', f'{profile.display_name} сдаёт сайт «{site.title}» в аренду за {price_per_day}/день',
                    link='/rentals/')
    return JsonResponse({'ok': True, 'rental_id': rental.id})


@login_required
@require_POST
def rental_accept(request, rental_id):
    profile = request.user.game_profile
    rental = get_object_or_404(SiteRental, id=rental_id, is_active=True, tenant__isnull=True)
    if rental.landlord_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя арендовать свой сайт'})
    days_left = max(1, (rental.ends_at - timezone.now()).days)
    total_cost = rental.price_per_day * days_left
    if profile.coins < total_cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {total_cost} монет за аренду'})
    profile.coins -= total_cost
    profile.save(update_fields=['coins'])
    rental.landlord.coins += total_cost
    rental.landlord.save(update_fields=['coins'])
    rental.tenant = profile
    rental.total_paid = total_cost
    rental.save()
    notify(rental.landlord, 'system', f'Ваш сайт «{rental.site.title}» арендован',
           f'Арендатор: {profile.display_name}. +{total_cost} монет.')
    return JsonResponse({'ok': True, 'cost': total_cost})


@login_required
@require_POST
def rental_cancel(request, rental_id):
    profile = request.user.game_profile
    rental = get_object_or_404(SiteRental, id=rental_id, is_active=True)
    if rental.landlord_id != profile.id:
        return JsonResponse({'ok': False, 'error': 'Только арендодатель может отменить'})
    rental.is_active = False
    rental.save()
    rental.site.is_rented_out = False
    rental.site.save(update_fields=['is_rented_out'])
    if rental.tenant:
        notify(rental.tenant, 'system', f'Аренда сайта «{rental.site.title}» отменена')
    return JsonResponse({'ok': True})


# ==================== SITE TEMPLATES ====================

@login_required
def site_templates_list(request):
    profile = request.user.game_profile
    search = (request.GET.get('search') or '').strip()
    category = request.GET.get('category', '')
    sort = request.GET.get('sort', 'popular')

    templates = SiteTemplate.objects.all()
    if search:
        templates = templates.filter(Q(name__icontains=search) | Q(description__icontains=search))
    if category:
        templates = templates.filter(category=category)

    if sort == 'new':
        templates = templates.order_by('-created_at')
    elif sort == 'name':
        templates = templates.order_by('name')
    else:
        templates = templates.order_by('-uses', '-created_at')

    categories = SiteTemplate.objects.values('category').annotate(count=Count('id')).order_by('-count')
    my_sites = profile.sites.all().order_by('-is_current')

    return render(request, 'game/site_templates.html', {
        'profile': profile, 'templates': templates[:50],
        'categories': categories,
        'search': search, 'category': category, 'sort': sort,
        'my_sites': my_sites,
    })


@login_required
@require_POST
def site_template_apply(request, template_id):
    profile = request.user.game_profile
    template = get_object_or_404(SiteTemplate, id=template_id)
    site_id = request.POST.get('site_id')
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()
    site.bg_color = template.bg_color
    site.save(update_fields=['bg_color'])
    site.blocks.all().delete()
    for i, b in enumerate(template.blocks):
        SiteBlock.objects.create(
            site=site,
            block_type=b.get('type', 'text_normal'),
            content=sanitize_html(b.get('content', '')),
            order=i,
        )
    template.uses += 1
    template.save(update_fields=['uses'])
    notify(profile, 'system', f'Шаблон «{template.name}» применён',
           f'Сайт «{site.title}» обновлён.', link=f'/site/{profile.id}/{site.id}/')
    return JsonResponse({'ok': True, 'site_id': site.id})


# ==================== SITE MANAGE ====================

@login_required
def site_manage(request, site_id=None, player_id=None):
    profile = request.user.game_profile
    if site_id:
        site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    else:
        site = profile.ensure_site()

    days = 7
    today = timezone.now().date()
    start = today - timedelta(days=days - 1)
    an = {a.date: a for a in site.analytics.filter(date__gte=start)}
    analytics_chart = []
    for i in range(days):
        day = start + timedelta(days=i)
        a = an.get(day)
        analytics_chart.append({
            'date': day.strftime('%d.%m'),
            'visits': a.visits if a else 0,
            'unique': a.unique_visits if a else 0,
            'conversions': a.conversions if a else 0,
        })
    max_v = max([a['visits'] for a in analytics_chart], default=1) or 1
    for a in analytics_chart:
        a['pct'] = max(4, int((a['visits'] / max_v) * 100))

    upgrades = site.upgrades.all()
    insurances = site.insurances.all()
    collaborators = site.collaborators.select_related('profile')

    events = []
    for log in site.traffic_logs.all().order_by('-date')[:14]:
        if log.bots_gained > 0 or log.income_earned > 0:
            events.append({
                'date': log.date,
                'kind': 'traffic',
                'icon': '👥',
                'title': f'+{log.bots_gained} посетителей',
                'body': f'Трафик: {log.traffic}' + (f' · доход: +{log.income_earned} 💰' if log.income_earned else ''),
            })
    if site.is_hacked():
        events.insert(0, {
            'date': timezone.now().date(),
            'kind': 'hack',
            'icon': '⚠️',
            'title': 'Сайт взломан',
            'body': f'Действует до {site.hacked_until.strftime("%d.%m %H:%M")}',
        })

    return render(request, 'game/site_manage.html', {
        'profile': profile, 'site': site,
        'analytics_chart': analytics_chart,
        'upgrades': upgrades, 'insurances': insurances,
        'collaborators': collaborators,
        'events': events,
        'defense_upgrade_cost': 100 * (site.upgrades.count() + 1),
        'insurance_cost': max(200, site.traffic * 2),
        'insurance_payout': max(500, site.traffic * 5),
    })


@csrf_exempt
@login_required
@require_POST
def site_seo_update(request):
    profile = request.user.game_profile
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'})
    site = get_object_or_404(PlayerSite, id=data.get('site_id'), player=profile)
    site.seo_title = (data.get('seo_title') or '')[:160]
    site.seo_description = (data.get('seo_description') or '')[:500]
    site.seo_keywords = (data.get('seo_keywords') or '')[:255]
    score = 0
    if len(site.seo_title) >= 20:
        score += 20
    if len(site.seo_description) >= 100:
        score += 30
    if site.seo_keywords.strip():
        score += 20
    if site.domain_name:
        score += 15
    if site.design:
        score += 15
    site.seo_score = min(100, score)
    site.save(update_fields=['seo_title', 'seo_description', 'seo_keywords', 'seo_score'])
    return JsonResponse({'ok': True, 'score': site.seo_score})


@csrf_exempt
@login_required
@require_POST
def site_domain_set(request):
    profile = request.user.game_profile
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'})
    site = get_object_or_404(PlayerSite, id=data.get('site_id'), player=profile)
    domain = (data.get('domain_name') or '').strip().lower()
    if domain and (len(domain) < 3 or len(domain) > 80):
        return JsonResponse({'ok': False, 'error': 'Длина домена: 3-80 символов'})
    if domain and PlayerSite.objects.filter(domain_name=domain).exclude(id=site.id).exists():
        return JsonResponse({'ok': False, 'error': 'Домен уже занят'})
    cost = 300 if domain and not site.domain_name else 0
    if cost and profile.coins < cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {cost} монет для регистрации'})
    if cost:
        profile.coins -= cost
        profile.save(update_fields=['coins'])
    site.domain_name = domain
    site.save(update_fields=['domain_name'])
    return JsonResponse({'ok': True, 'domain': domain})


@login_required
@require_POST
def defense_upgrade_buy(request, site_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    kind = request.POST.get('kind', 'firewall')
    valid_kinds = {k for k, _ in DefenseUpgrade.KINDS}
    if kind not in valid_kinds:
        return JsonResponse({'ok': False, 'error': 'Неверный тип'})
    cost = 100 * (site.upgrades.count() + 1)
    if profile.coins < cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {cost} монет'})
    profile.coins -= cost
    profile.save(update_fields=['coins'])
    bonus = 5 + site.upgrades.count() * 2
    DefenseUpgrade.objects.create(site=site, kind=kind, bonus=bonus, cost=cost)
    site.defense_bonus += bonus
    site.save(update_fields=['defense_bonus'])
    return JsonResponse({'ok': True, 'bonus': bonus, 'defense': site.effective_defense()})


@login_required
@require_POST
def insurance_buy(request, site_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    cost = max(200, site.traffic * 2)
    payout = max(500, site.traffic * 5)
    if profile.coins < cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {cost} монет'})
    profile.coins -= cost
    profile.save(update_fields=['coins'])
    SiteInsurance.objects.create(site=site, cost=cost, payout=payout,
                                  until=timezone.now() + timedelta(days=7))
    site.insurance_until = timezone.now() + timedelta(days=7)
    site.save(update_fields=['insurance_until'])
    return JsonResponse({'ok': True, 'payout': payout})


@login_required
@require_POST
def collaborator_add(request, site_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    username = (request.POST.get('username') or '').strip()
    if not username:
        return JsonResponse({'ok': False, 'error': 'Введите никнейм'})
    user = User.objects.filter(username=username).first()
    if not user or not hasattr(user, 'game_profile'):
        return JsonResponse({'ok': False, 'error': 'Игрок не найден'})
    if user.id == request.user.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя добавить себя'})
    if SiteCollaborator.objects.filter(site=site, profile=user.game_profile).exists():
        return JsonResponse({'ok': False, 'error': 'Уже соавтор'})
    SiteCollaborator.objects.create(site=site, profile=user.game_profile, can_edit=True)
    notify(user.game_profile, 'system', f'Вы стали соавтором сайта «{site.title}»',
           f'Владелец: {profile.display_name}.')
    return JsonResponse({'ok': True})


@login_required
@require_POST
def collaborator_remove(request, site_id, profile_id):
    profile = request.user.game_profile
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    SiteCollaborator.objects.filter(site=site, profile_id=profile_id).delete()
    return JsonResponse({'ok': True})


# ==================== WORLD / ACHIEVEMENTS / PERKS ====================

@login_required
def world_feed(request):
    profile = request.user.game_profile
    kind_filter = request.GET.get('kind', '')

    events = WorldEvent.objects.all()
    if kind_filter:
        events = events.filter(kind=kind_filter)
    events = events[:100]

    trending_sites = PlayerSite.objects.select_related('player').order_by('-traffic')[:5]
    active_wars = list(AllianceWar.objects.filter(status='active').select_related('alliance_a', 'alliance_b')[:5])
    top_alliances = list(Alliance.objects.all()[:10])
    for a in top_alliances:
        a.rating = a.total_traffic()
    top_alliances.sort(key=lambda x: -(x.rating or 0))

    kinds = list(WorldEvent.objects.values_list('kind', flat=True).distinct())

    return render(request, 'game/world_feed.html', {
        'profile': profile,
        'events': events,
        'trending_sites': trending_sites,
        'active_wars': active_wars,
        'top_alliances': top_alliances[:5],
        'kind_filter': kind_filter,
        'kinds': kinds,
    })


@login_required
def achievements_list(request):
    profile = request.user.game_profile
    check_achievements(profile)
    all_ach = list(Achievement.objects.all().order_by('key'))
    earned_ids = set(PlayerAchievement.objects.filter(profile=profile).values_list('achievement_id', flat=True))
    earned_rows = {pa.achievement_id: pa for pa in PlayerAchievement.objects.filter(profile=profile).select_related('achievement')}

    rows_by_cat = {}
    for a in all_ach:
        cur, tgt, pct = _achievement_progress(profile, a.key)
        earned = a.id in earned_ids
        row = {
            'achievement': a,
            'earned': earned,
            'row': earned_rows.get(a.id),
            'progress_cur': cur,
            'progress_tgt': tgt,
            'progress_pct': 100 if earned else pct,
        }
        cat = ACHIEVEMENT_CATEGORIES.get(a.key, 'Разное')
        rows_by_cat.setdefault(cat, []).append(row)

    total = len(all_ach)
    earned_count = len(earned_ids)
    completion_pct = int(earned_count / total * 100) if total else 0
    rl, _ = RoleLevel.objects.get_or_create(profile=profile)

    return render(request, 'game/achievements.html', {
        'profile': profile,
        'rows_by_cat': rows_by_cat,
        'total': total,
        'earned_count': earned_count,
        'completion_pct': completion_pct,
        'role_level': rl,
    })


@login_required
def role_perks(request):
    profile = request.user.game_profile
    rl, _ = RoleLevel.objects.get_or_create(profile=profile)

    PERK_DEFS = [
        ('perk_design_quality', 'Качество дизайна', '+1 к качеству дизайна за уровень', 'designer', '🎨'),
        ('perk_programmer_speed', 'Скорость кодинга', 'Скидка на создание сайта', 'programmer', '💻'),
        ('perk_marketer_boost', 'Эффективность рекламы', '+5% к бусту кампании за уровень', 'marketer', '📈'),
        ('perk_lawyer_fee', 'Гонорар юриста', '+10% к гонорару за уровень', 'lawyer', '⚖️'),
        ('perk_hacker_chance', 'Точность взлома', '+2% к шансу за уровень', 'hacker', '🕶️'),
        ('perk_investor_return', 'Доход инвестора', '+5% к дивидендам за уровень', 'investor', '💼'),
        ('perk_seo_score', 'SEO-мастерство', '+10 к SEO-скору за уровень', 'seo', '🔍'),
    ]

    perks = []
    total_spent = 0
    for field, name, desc, role, icon in PERK_DEFS:
        val = getattr(rl, field)
        total_spent += sum(100 + i * 100 for i in range(val))
        cost_next = 100 + val * 100
        perks.append({
            'field': field, 'name': name, 'desc': desc, 'icon': icon, 'role': role,
            'value': val, 'max': 5,
            'is_mine': role == profile.role,
            'cost_next': cost_next,
            'can_upgrade': val < 5 and profile.coins >= cost_next,
        })

    return render(request, 'game/role_perks.html', {
        'profile': profile, 'role_level': rl, 'perks': perks,
        'total_spent': total_spent,
    })


@login_required
@require_POST
def perk_upgrade(request, perk_key):
    profile = request.user.game_profile
    rl, _ = RoleLevel.objects.get_or_create(profile=profile)
    valid_fields = {
        'perk_design_quality', 'perk_programmer_speed', 'perk_marketer_boost',
        'perk_lawyer_fee', 'perk_hacker_chance', 'perk_investor_return', 'perk_seo_score',
    }
    if perk_key not in valid_fields:
        return JsonResponse({'ok': False, 'error': 'Неизвестный перк'})
    current = getattr(rl, perk_key)
    if current >= 5:
        return JsonResponse({'ok': False, 'error': 'Максимальный уровень'})
    cost = 100 + current * 100
    if profile.coins < cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {cost} монет'})
    profile.coins -= cost
    profile.save(update_fields=['coins'])
    setattr(rl, perk_key, current + 1)
    rl.save()
    return JsonResponse({'ok': True, 'new_level': current + 1})


# ==================== ALLIANCE: TREASURY / CHAT / TREATIES ====================

@login_required
def alliance_treasury(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    member = alliance.members.filter(profile=profile).first()
    if not member:
        return redirect('alliance_detail', alliance_id=alliance_id)
    logs = alliance.treasury_logs.select_related('profile').all()[:50]
    upgrade_cost = alliance.level * 1000
    return render(request, 'game/alliance_treasury.html', {
        'alliance': alliance, 'profile': profile, 'member': member,
        'logs': logs, 'upgrade_cost': upgrade_cost,
    })


@login_required
@require_POST
def alliance_treasury_deposit(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if not alliance.members.filter(profile=profile).exists():
        return JsonResponse({'ok': False, 'error': 'Вы не в альянсе'})
    try:
        amount = int(request.POST.get('amount', 0))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректная сумма'})
    if amount < 1:
        return JsonResponse({'ok': False, 'error': 'Минимум 1 монета'})
    if profile.coins < amount:
        return JsonResponse({'ok': False, 'error': f'Недостаточно монет (у вас {profile.coins})'})
    profile.coins -= amount
    profile.save(update_fields=['coins'])
    alliance.treasury += amount
    alliance.save(update_fields=['treasury'])
    AllianceTreasuryLog.objects.create(alliance=alliance, profile=profile,
                                        amount=amount, kind='deposit')
    return JsonResponse({'ok': True, 'treasury': alliance.treasury})


@login_required
@require_POST
def alliance_treasury_withdraw(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if alliance.leader_id != profile.id:
        return JsonResponse({'ok': False, 'error': 'Только лидер может выводить'})
    try:
        amount = int(request.POST.get('amount', 0))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректная сумма'})
    if amount < 1 or amount > alliance.treasury:
        return JsonResponse({'ok': False, 'error': 'Некорректная сумма'})
    alliance.treasury -= amount
    alliance.save(update_fields=['treasury'])
    profile.coins += amount
    profile.save(update_fields=['coins'])
    AllianceTreasuryLog.objects.create(alliance=alliance, profile=profile,
                                        amount=-amount, kind='withdraw')
    return JsonResponse({'ok': True, 'treasury': alliance.treasury})


@login_required
@require_POST
def alliance_treasury_upgrade(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if alliance.leader_id != profile.id:
        return JsonResponse({'ok': False, 'error': 'Только лидер'})
    cost = alliance.level * 1000
    if alliance.treasury < cost:
        return JsonResponse({'ok': False, 'error': f'Нужно {cost} монет в казне'})
    alliance.treasury -= cost
    alliance.level += 1
    alliance.traffic_bonus_pct = min(50, alliance.traffic_bonus_pct + 3)
    alliance.defense_bonus = min(30, alliance.defense_bonus + 2)
    alliance.save()
    AllianceTreasuryLog.objects.create(alliance=alliance, profile=profile,
                                        amount=-cost, kind='bonus', reason=f'Апгрейд до ур. {alliance.level}')
    log_world_event('alliance', f'Альянс «{alliance.name}» улучшен до ур. {alliance.level}',
                    link=f'/alliances/{alliance.id}/')
    return JsonResponse({'ok': True, 'level': alliance.level})


@login_required
def alliance_chat(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if not alliance.members.filter(profile=profile).exists():
        return redirect('alliance_detail', alliance_id=alliance_id)
    messages = alliance.messages.select_related('author').order_by('-created_at')[:100]
    return render(request, 'game/alliance_chat.html', {
        'alliance': alliance, 'profile': profile, 'messages': list(reversed(list(messages))),
    })


@csrf_exempt
@login_required
@require_POST
def alliance_chat_send(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    if not alliance.members.filter(profile=profile).exists():
        return JsonResponse({'ok': False, 'error': 'Вы не в альянсе'})
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad json'})
    text = (data.get('text') or '').strip()[:1000]
    if not text:
        return JsonResponse({'ok': False, 'error': 'Пустое сообщение'})
    msg = AllianceMessage.objects.create(alliance=alliance, author=profile, text=text)
    return JsonResponse({'ok': True, 'id': msg.id, 'created_at': msg.created_at.strftime('%H:%M')})


@login_required
@require_POST
def alliance_treaty_create(request, alliance_id):
    profile = request.user.game_profile
    target = get_object_or_404(Alliance, id=alliance_id)
    my_member = profile.alliances.select_related('alliance').first()
    if not my_member or my_member.role != 'leader':
        return JsonResponse({'ok': False, 'error': 'Только лидер'})
    my_alliance = my_member.alliance
    if my_alliance.id == target.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя договор с собой'})
    kind = request.POST.get('kind', 'nap')
    if kind not in ('nap', 'alliance'):
        return JsonResponse({'ok': False, 'error': 'Неверный тип'})
    if AllianceTreaty.objects.filter(
        Q(alliance_a=my_alliance, alliance_b=target) | Q(alliance_a=target, alliance_b=my_alliance),
        status__in=['pending', 'active']
    ).exists():
        return JsonResponse({'ok': False, 'error': 'Уже есть активный/ожидающий договор'})
    tr = AllianceTreaty.objects.create(
        alliance_a=my_alliance, alliance_b=target,
        kind=kind, status='pending', created_by=profile,
        expires_at=timezone.now() + timedelta(days=7),
    )
    for m in target.members.all():
        notify(m.profile, 'system',
               f'Альянс {my_alliance.name} предлагает {tr.get_kind_display()}',
               f'Ответьте на странице договоров.',
               link=f'/alliances/{target.id}/treaties/')
    return JsonResponse({'ok': True, 'treaty_id': tr.id})


@login_required
@require_POST
def alliance_treaty_respond(request, treaty_id):
    profile = request.user.game_profile
    treaty = get_object_or_404(AllianceTreaty, id=treaty_id, status='pending')
    my_member = profile.alliances.select_related('alliance').first()
    if not my_member or my_member.role != 'leader':
        return JsonResponse({'ok': False, 'error': 'Только лидер'})
    if treaty.alliance_b_id != my_member.alliance_id:
        return JsonResponse({'ok': False, 'error': 'Вы не адресат'})
    action = request.POST.get('action')
    if action == 'accept':
        treaty.status = 'active'
        treaty.save()
        for a in (treaty.alliance_a, treaty.alliance_b):
            for m in a.members.all():
                notify(m.profile, 'system', f'Договор {treaty.get_kind_display()} подписан',
                       f'Между {treaty.alliance_a.name} и {treaty.alliance_b.name}.',
                       link=f'/alliances/{a.id}/')
        log_world_event('treaty', f'Договор {treaty.get_kind_display()}: {treaty.alliance_a.name} ↔ {treaty.alliance_b.name}')
    elif action == 'reject':
        treaty.status = 'rejected'
        treaty.save()
        notify(treaty.created_by, 'system', f'Договор отклонён',
               f'Альянс {my_member.alliance.name} отклонил ваше предложение.')
    return JsonResponse({'ok': True})


@login_required
def alliance_treaties_list(request, alliance_id):
    alliance = get_object_or_404(Alliance, id=alliance_id)
    profile = request.user.game_profile
    treaties = AllianceTreaty.objects.filter(
        Q(alliance_a=alliance) | Q(alliance_b=alliance)
    ).select_related('alliance_a', 'alliance_b', 'created_by').order_by('-created_at')[:50]
    my_member = profile.alliances.select_related('alliance').first()
    my_alliance = my_member.alliance if my_member else None
    all_alliances = Alliance.objects.all().order_by('name')
    return render(request, 'game/alliance_treaties.html', {
        'alliance': alliance, 'profile': profile, 'treaties': treaties,
        'my_alliance': my_alliance,
        'my_role': my_member.role if my_member else None,
        'all_alliances': all_alliances,
    })


# ==================== HACK LOGS ====================

@login_required
def hack_logs(request):
    profile = request.user.game_profile
    filter_type = request.GET.get('filter', 'all')

    all_logs = HackLog.objects.filter(
        Q(hacker=profile) | Q(target_site__player=profile)
    ).select_related('hacker', 'target_site', 'target_site__player', 'order').order_by('-created_at')

    if filter_type == 'mine':
        logs = all_logs.filter(hacker=profile)
    elif filter_type == 'target':
        logs = all_logs.filter(target_site__player=profile)
    else:
        logs = all_logs

    stats = {
        'total': all_logs.filter(hacker=profile).count(),
        'success': all_logs.filter(hacker=profile, success=True).count(),
        'failed': all_logs.filter(hacker=profile, success=False).count(),
        'earned': all_logs.filter(hacker=profile, success=True).aggregate(s=Sum('reward'))['s'] or 0,
        'lost': all_logs.filter(hacker=profile, success=False).aggregate(s=Sum('penalty'))['s'] or 0,
        'defended': all_logs.filter(target_site__player=profile, success=False).count(),
    }

    return render(request, 'game/hack_logs.html', {
        'profile': profile,
        'logs': logs[:100],
        'stats': stats,
        'filter_type': filter_type,
    })


@login_required
@require_POST
def counter_attack(request, log_id):
    """Ответная атака: цель — сайт, который взломал ваш сайт."""
    profile = request.user.game_profile
    log = get_object_or_404(HackLog, id=log_id, target_site__player=profile, success=True)
    if profile.role != 'hacker':
        return JsonResponse({'ok': False, 'error': 'Только хакер может контратаковать'})
    target = log.hacker.site
    if not target:
        return JsonResponse({'ok': False, 'error': 'У цели нет сайта'})
    if profile.coins < 50:
        return JsonResponse({'ok': False, 'error': 'Нужно 50 монет на подготовку'})
    profile.coins -= 50
    profile.save(update_fields=['coins'])
    chance = 0.4 + profile.reputation * 0.02 - target.effective_defense() * 0.005
    chance = max(0.1, min(0.9, chance))
    if random.random() < chance:
        target.hacked_until = timezone.now() + timedelta(hours=3)
        target.save()
        HackLog.objects.create(hacker=profile, target_site=target, success=True, chance=chance)
        notify(log.hacker, 'hack', f'Ваш сайт «{target.title}» взломан в ответ!',
               f'Мститель: {profile.display_name}.')
        return JsonResponse({'ok': True, 'message': '✅ Контратака успешна!'})
    else:
        HackLog.objects.create(hacker=profile, target_site=target, success=False, chance=chance)
        apply_rep(profile, -1, 'Провал контратаки')
        return JsonResponse({'ok': True, 'message': '❌ Контратака провалилась'})

# ==================== INVESTOR / SEO ====================

@login_required
def investor_dashboard(request):
    profile = request.user.game_profile
    if profile.role != 'investor':
        return redirect('role_choose')
    sites = PlayerSite.objects.select_related('player').exclude(player=profile).order_by('-traffic')[:50]
    investments = []  # placeholder if model not exists
    return render(request, 'game/investor_dashboard.html', {
        'profile': profile, 'sites': sites, 'investments': investments,
    })


@login_required
@require_POST
def investor_invest(request, site_id):
    profile = request.user.game_profile
    if profile.role != 'investor':
        return JsonResponse({'ok': False, 'error': 'Только для инвесторов'}, status=403)
    site = get_object_or_404(PlayerSite, id=site_id)
    if site.player_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя инвестировать в свой сайт'})
    try:
        amount = int(request.POST.get('amount', 100))
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Некорректная сумма'})
    if amount < 50:
        return JsonResponse({'ok': False, 'error': 'Минимум 50 монет'})
    if profile.coins < amount:
        return JsonResponse({'ok': False, 'error': 'Недостаточно монет'})
    boost = max(5, amount // 10)
    profile.coins -= amount
    profile.save(update_fields=['coins'])
    site.traffic += boost
    site.save()
    site.refresh_level()
    notify(site.player, 'system', 'Инвестиция в ваш сайт',
           f'Инвестор {profile.display_name} вложил {amount} монет (+{boost} трафика).')
    return JsonResponse({'ok': True, 'boost': boost})


@login_required
def seo_dashboard(request):
    profile = request.user.game_profile
    if profile.role != 'seo':
        return redirect('role_choose')
    sites = PlayerSite.objects.select_related('player').exclude(player=profile).order_by('-traffic')[:50]
    return render(request, 'game/seo_dashboard.html', {
        'profile': profile, 'sites': sites,
    })


@login_required
@require_POST
def seo_boost(request, site_id):
    profile = request.user.game_profile
    if profile.role != 'seo':
        return JsonResponse({'ok': False, 'error': 'Только для SEO-специалистов'}, status=403)
    site = get_object_or_404(PlayerSite, id=site_id)
    if site.player_id == profile.id:
        return JsonResponse({'ok': False, 'error': 'Нельзя продвигать свой сайт'})
    try:
        amount = int(request.POST.get('amount', 100))
    except (ValueError, TypeError):
        amount = 100
    if amount < 50:
        return JsonResponse({'ok': False, 'error': 'Минимум 50 монет'})
    if profile.coins < amount:
        return JsonResponse({'ok': False, 'error': 'Недостаточно монет'})
    gain = max(5, amount // 15)
    profile.coins -= amount
    profile.save(update_fields=['coins'])
    site.seo_score = min(100, (site.seo_score or 0) + gain)
    site.save(update_fields=['seo_score'])
    notify(site.player, 'system', 'SEO-буст вашего сайта',
           f'SEO-специалист {profile.display_name} поднял SEO-скор на +{gain}.')
    return JsonResponse({'ok': True, 'seo_score': site.seo_score, 'gain': gain})


# ==================== BROWSER / SEARCH / SITE CONTENT ====================

NEWS_SOURCES = {
    'hack':     'OSA Security',
    'war':      'Военный вестник',
    'sale':     'Бизнес-лента',
    'alliance': 'Альянс-инфо',
    'auction':  'Аукционный зал',
    'order':    'Гильдия разработчиков',
    'rental':   'Недвижимость',
    'treaty':   'Дипкурьер',
    'info':     'OSA News',
}

NEWS_ICONS = {
    'hack':     '🕶️',
    'war':      '⚔️',
    'sale':     '💰',
    'alliance': '⚔️',
    'auction':  '🎯',
    'order':    '📋',
    'rental':   '🏠',
    'treaty':   '📜',
    'info':     '📰',
}


@login_required
def browser_start(request):
    """Стартовая страница внутреннего браузера: поиск + лента + тренды."""
    profile = request.user.game_profile

    news_items = []
    for e in WorldEvent.objects.all()[:20]:
        news_items.append({
            'title': e.title,
            'body': (e.body or '')[:140],
            'link': e.link or '/world/',
            'kind': e.kind,
            'source': NEWS_SOURCES.get(e.kind, 'OSA News'),
            'icon': NEWS_ICONS.get(e.kind, '📰'),
            'created_at': e.created_at,
        })

    trending_sites = list(
        PlayerSite.objects.select_related('player').order_by('-traffic')[:8]
    )
    top_players = list(
        PlayerProfile.objects
        .annotate(total_t=Sum('sites__traffic'))
        .filter(total_t__gt=0)
        .order_by('-total_t')[:5]
    )
    top_alliances = list(Alliance.objects.all()[:10])
    for a in top_alliances:
        a.rating = a.total_traffic()
    top_alliances.sort(key=lambda x: -(x.rating or 0))

    return render(request, 'game/browser.html', {
        'profile': profile,
        'news': news_items,
        'trending_sites': trending_sites,
        'top_players': top_players,
        'top_alliances': top_alliances[:5],
    })


@login_required
def site_content_page(request, player_id, site_id):
    """Чистый контент сайта для показа внутри iframe браузера."""
    profile = get_object_or_404(PlayerProfile, id=player_id)
    site = get_object_or_404(PlayerSite, id=site_id, player=profile)
    blocks = site.blocks.all().order_by('order')
    is_owner = (profile.user_id == request.user.id)

    logs_asc = list(site.traffic_logs.all().order_by('date')[:7])
    max_tr = max([l.traffic for l in logs_asc], default=1) or 1
    traffic_chart = []
    for l in logs_asc:
        pct = int((l.traffic / max_tr) * 100) if max_tr > 0 else 0
        traffic_chart.append({
            'date': l.date.strftime('%d.%m'),
            'traffic': l.traffic,
            'height': max(4, pct),
        })

    return render(request, 'game/site_content.html', {
        'player': profile,
        'site': site,
        'blocks': blocks,
        'is_owner': is_owner,
        'is_hacked': site.is_hacked(),
        'effective_defense': site.effective_defense(),
        'traffic_chart': traffic_chart,
    })


def _match_all_words(qs, words, fields):
    flt = Q()
    for w in words:
        word_q = Q()
        for f in fields:
            word_q |= Q(**{f'{f}__icontains': w})
        flt &= word_q
    return qs.filter(flt)


@login_required
def api_search(request):
    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'ok': True, 'total': 0, 'groups': {}, 'q': q})

    words = q.lower().split()
    if not words:
        return JsonResponse({'ok': True, 'total': 0, 'groups': {}, 'q': q})

    groups = {}
    total = 0

    # Страницы
    static_pages = [
        {'title': 'Карта', 'url': '/map/', 'icon': '🗺', 'subtitle': 'Город игроков и сайтов'},
        {'title': 'Серверы', 'url': '/servers/', 'icon': '🖥', 'subtitle': 'Управление вашими сайтами'},
        {'title': 'Рынок', 'url': '/market/', 'icon': '🛒', 'subtitle': 'Дизайны, сайты, услуги'},
        {'title': 'Аукционы', 'url': '/auctions/', 'icon': '🎯', 'subtitle': 'Аукционы лотов'},
        {'title': 'Заказы на разработку', 'url': '/orders/', 'icon': '📋', 'subtitle': 'Заказы на разработку сайтов'},
        {'title': 'Аренда сайтов', 'url': '/rentals/', 'icon': '🏠', 'subtitle': 'Сдать или арендовать сайт'},
        {'title': 'Шаблоны сайтов', 'url': '/templates/', 'icon': '📐', 'subtitle': 'Готовые шаблоны'},
        {'title': 'Мои работы', 'url': '/works/', 'icon': '📁', 'subtitle': 'Ваши дизайны и сайты'},
        {'title': 'Альянсы', 'url': '/alliances/', 'icon': '⚔️', 'subtitle': 'Объединения игроков'},
        {'title': 'Достижения', 'url': '/achievements/', 'icon': '🏆', 'subtitle': 'Ваши награды'},
        {'title': 'Лента мира', 'url': '/world/', 'icon': '🌍', 'subtitle': 'Что происходит в мире'},
        {'title': 'Перки роли', 'url': '/perks/', 'icon': '⭐', 'subtitle': 'Прокачка роли'},
        {'title': 'Профиль', 'url': '/profile/', 'icon': '👤', 'subtitle': 'Ваш аккаунт'},
        {'title': 'Уведомления', 'url': '/notifications/', 'icon': '🔔', 'subtitle': 'События для вас'},
    ]
    matched_pages = [
        {'title': p['title'], 'url': p['url'], 'icon': p['icon'], 'subtitle': p['subtitle']}
        for p in static_pages
        if all(w in (p['title'] + ' ' + p['subtitle']).lower() for w in words)
    ]
    if matched_pages:
        groups['page'] = matched_pages
        total += len(matched_pages)

    # Сайты — с SEO-ранжированием
    site_fields = ['title', 'description', 'seo_title', 'seo_description', 'seo_keywords', 'domain_name']
    matched_sites = list(
        _match_all_words(PlayerSite.objects.select_related('player'), words, site_fields)[:30]
    )
    matched_sites.sort(key=lambda s: -((s.seo_score or 0) * 3 + min(s.traffic or 0, 2000) // 20 + (s.level or 1) * 5))
    matched_sites = matched_sites[:15]
    if matched_sites:
        groups['site'] = [{
            'title': s.title,
            'subtitle': s.description or s.seo_description or 'Сайт игрока',
            'url': f"/site/{s.player.id}/{s.id}/content/",
            'icon': '🖥',
            'meta': f"👥 {s.traffic} · 🔍 SEO {s.seo_score}",
        } for s in matched_sites]
        total += len(groups['site'])

    # Игроки
    player_q = Q()
    for w in words:
        player_q &= (Q(display_name__icontains=w) | Q(user__username__icontains=w))
    players = list(PlayerProfile.objects.filter(player_q).select_related('user')[:10])
    if players:
        groups['player'] = [{
            'title': p.display_name,
            'subtitle': f"{p.get_role_display()} · {p.total_traffic()} трафика",
            'url': f"/site/{p.id}/",
            'icon': '👤',
            'meta': f"⭐ {p.reputation}",
        } for p in players]
        total += len(groups['player'])

    # Дизайны
    designs = list(
        _match_all_words(Design.objects.filter(is_listed=True).select_related('author'), words, ['title', 'description', 'style'])[:10]
    )
    if designs:
        groups['design'] = [{
            'title': d.title,
            'subtitle': d.description or f"{d.style}, качество {d.quality}",
            'url': f"/design/{d.id}/preview/",
            'icon': '🎨',
            'meta': f"{d.price} 💰",
        } for d in designs]
        total += len(groups['design'])

    # Лоты
    listings = list(
        _match_all_words(MarketListing.objects.filter(is_active=True).select_related('seller'), words, ['title', 'description'])[:10]
    )
    if listings:
        groups['listing'] = [{
            'title': l.title,
            'subtitle': l.description or f"{l.seller.display_name} · {l.get_kind_display()}",
            'url': '/market/',
            'icon': '🛒',
            'meta': f"{l.price} 💰",
        } for l in listings]
        total += len(groups['listing'])

    # Альянсы
    alliances = list(
        _match_all_words(Alliance.objects.select_related('leader'), words, ['name', 'tag', 'description'])[:10]
    )
    if alliances:
        groups['alliance'] = [{
            'title': a.name,
            'subtitle': a.description or f"Лидер: {a.leader.display_name}",
            'url': f"/alliances/{a.id}/",
            'icon': '⚔️',
            'meta': f"👥 {a.member_count()}",
        } for a in alliances]
        total += len(groups['alliance'])

    return JsonResponse({'ok': True, 'total': total, 'groups': groups, 'q': q})


# ==================== EXPORT / IMPORT ====================

@login_required
def export_data(request):
    profile = request.user.game_profile
    data = {
        'display_name': profile.display_name,
        'role': profile.role,
        'coins': profile.coins,
        'reputation': profile.reputation,
        'sites': list(profile.sites.values('id', 'title', 'traffic', 'level', 'defense', 'is_current')),
    }
    return JsonResponse({'ok': True, 'profile': data})


@login_required
@require_POST
def import_data(request):
    return JsonResponse({'ok': False, 'error': 'Импорт пока не реализован'})