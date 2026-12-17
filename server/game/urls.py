from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    path('', views.map_page, name='map_page'),
    path('map/', views.map_page, name='map_page_alias'),
    path('map/hacker/', views.map_hacker_page, name='map_hacker_page'),

    path('role/', views.role_choose, name='role_choose'),
    path('role/select/', views.role_select, name='role_select'),

    path('subscription/buy/', views.subscription_buy, name='subscription_buy'),

    path('servers/', views.servers_list, name='servers_list'),
    path('servers/create/', views.server_create, name='server_create'),
    path('servers/<int:site_id>/switch/', views.server_switch, name='server_switch'),
    path('servers/<int:site_id>/delete/', views.server_delete, name='server_delete'),

    path('site/<int:player_id>/', views.player_site_page, name='player_site_page'),
    path('site/<int:player_id>/<int:site_id>/', views.player_site_page, name='player_site_page_id'),
    path('site/<int:player_id>/editor/', views.site_editor, name='site_editor'),
    path('site/<int:player_id>/<int:site_id>/editor/', views.site_editor, name='site_editor_id'),
    path('site/<int:player_id>/save/', views.site_save, name='site_save'),
    path('api/site/update/', views.site_update, name='site_update'),
    path('api/site/blocks/update/', views.site_blocks_update, name='site_blocks_update'),

    # Управление сайтом
    path('site/manage/', views.site_manage, name='site_manage'),
    path('site/manage/<int:site_id>/', views.site_manage, name='site_manage_id'),
    path('site/<int:player_id>/<int:site_id>/content/', views.site_content_page, name='site_content_page'),
    path('browser/', views.browser_start, name='browser_start'),
    path('api/search/', views.api_search, name='api_search'),
    path('site/<int:player_id>/<int:site_id>/manage/', views.site_manage, name='site_manage_with_player'),
    path('api/site/seo/', views.site_seo_update, name='site_seo_update'),
    path('api/site/domain/', views.site_domain_set, name='site_domain_set'),
    path('site/<int:site_id>/defense-upgrade/', views.defense_upgrade_buy, name='defense_upgrade_buy'),
    path('site/<int:site_id>/insurance/', views.insurance_buy, name='insurance_buy'),
    path('site/<int:site_id>/collaborator/add/', views.collaborator_add, name='collaborator_add'),
    path('site/<int:site_id>/collaborator/<int:profile_id>/remove/', views.collaborator_remove, name='collaborator_remove'),

    path('works/', views.works, name='works'),
    path('works/create/', views.work_create, name='work_create'),

    path('market/', views.market, name='market'),
    path('market/create/', views.market_create, name='market_create'),
    path('market/buy/<int:listing_id>/', views.market_buy, name='market_buy'),
    path('market/cancel/<int:listing_id>/', views.market_cancel, name='market_cancel'),

    # Аукционы
    path('auctions/', views.auctions_list, name='auctions_list'),
    path('auctions/create/', views.auction_create, name='auction_create'),
    path('auctions/<int:auction_id>/', views.auction_detail, name='auction_detail'),
    path('auctions/<int:auction_id>/bid/', views.auction_bid, name='auction_bid'),

    # Заказы на разработку
    path('orders/', views.site_orders_list, name='site_orders_list'),
    path('orders/create/', views.site_order_create, name='site_order_create'),
    path('orders/<int:order_id>/take/', views.site_order_take, name='site_order_take'),
    path('orders/<int:order_id>/submit/', views.site_order_submit, name='site_order_submit'),
    path('orders/<int:order_id>/accept/', views.site_order_accept, name='site_order_accept'),
    path('orders/<int:order_id>/cancel/', views.site_order_cancel, name='site_order_cancel'),

    # Аренда
    path('rentals/', views.rentals_list, name='rentals_list'),
    path('rentals/create/', views.rental_create, name='rental_create'),
    path('rentals/<int:rental_id>/accept/', views.rental_accept, name='rental_accept'),
    path('rentals/<int:rental_id>/cancel/', views.rental_cancel, name='rental_cancel'),

    # Шаблоны
    path('templates/', views.site_templates_list, name='site_templates_list'),
    path('templates/<int:template_id>/apply/', views.site_template_apply, name='site_template_apply'),

    # Лента мира / достижения / перки
    path('world/', views.world_feed, name='world_feed'),
    path('achievements/', views.achievements_list, name='achievements_list'),
    path('perks/', views.role_perks, name='role_perks'),
    path('perks/upgrade/<str:perk_key>/', views.perk_upgrade, name='perk_upgrade'),

    path('designer/', views.designer_studio, name='designer_studio'),
    path('designer/save/', views.design_save, name='design_save'),
    path('design/<int:design_id>/preview/', views.design_preview, name='design_preview'),
    path('design/<int:design_id>/raw/', views.design_raw, name='design_raw'),

    path('tools/', views.tools_home, name='tools_home'),

    path('tools/programmer/', views.programmer_editor, name='programmer_editor'),

    path('tools/marketer/', views.marketer_campaigns, name='marketer_campaigns'),
    path('tools/marketer/create/', views.marketer_campaign_create, name='marketer_campaign_create'),

    path('tools/lawyer/', views.lawyer_cases, name='lawyer_cases'),
    path('tools/lawyer/case/create/', views.lawyer_case_create, name='lawyer_case_create'),
    path('tools/lawyer/case/<int:case_id>/', views.lawyer_case_detail, name='lawyer_case_detail'),
    path('tools/lawyer/case/<int:case_id>/action/', views.lawyer_case_action, name='lawyer_case_action'),

    path('tools/hacker/', views.hacker_orders, name='hacker_orders'),
    path('tools/hacker/take/<int:order_id>/', views.hacker_take, name='hacker_take'),
    path('tools/hacker/execute/<int:order_id>/', views.hacker_execute, name='hacker_execute'),

    path('tools/investor/', views.investor_dashboard, name='investor_dashboard'),
    path('tools/investor/invest/<int:site_id>/', views.investor_invest, name='investor_invest'),

    path('tools/seo/', views.seo_dashboard, name='seo_dashboard'),
    path('tools/seo/boost/<int:site_id>/', views.seo_boost, name='seo_boost'),

    path('api/tools/designer/save/', views.api_designer_save, name='api_designer_save'),
    path('api/tools/programmer/save/', views.api_programmer_save, name='api_programmer_save'),
    path('api/tools/programmer/create-site/', views.api_programmer_create_site, name='api_programmer_create_site'),
    path('api/tools/programmer/designs/', views.api_programmer_designs, name='api_programmer_designs'),
    path('api/tools/marketer/campaign/', views.api_marketer_campaign, name='api_marketer_campaign'),
    path('api/tools/hacker/cmd/', views.api_hacker_cmd, name='api_hacker_cmd'),
    path('api/tools/lawyer/scan/', views.api_lawyer_scan, name='api_lawyer_scan'),
    path('api/tools/lawyer/file-case/', views.api_lawyer_file_case, name='api_lawyer_file_case'),

    path('notifications/', views.notifications_list, name='notifications_list'),
    path('api/notifications/read-all/', views.notifications_mark_read, name='notifications_mark_read'),
    path('api/notifications/read/<int:notif_id>/', views.notifications_mark_one, name='notifications_mark_one'),

    path('profile/', views.profile_view, name='profile_view'),

    path('alliances/', views.alliances_list, name='alliances_list'),
    path('alliances/create/', views.alliances_create, name='alliances_create'),
    path('alliances/<int:alliance_id>/', views.alliance_detail, name='alliance_detail'),
    path('alliances/join/<int:alliance_id>/', views.alliance_join, name='alliance_join'),
    path('alliances/leave/<int:alliance_id>/', views.alliance_leave, name='alliance_leave'),
    path('alliances/<int:alliance_id>/war/', views.alliance_war_declare, name='alliance_war_declare'),

    # Казна / чат / договоры
    path('alliances/<int:alliance_id>/treasury/', views.alliance_treasury, name='alliance_treasury'),
    path('alliances/<int:alliance_id>/treasury/deposit/', views.alliance_treasury_deposit, name='alliance_treasury_deposit'),
    path('alliances/<int:alliance_id>/treasury/withdraw/', views.alliance_treasury_withdraw, name='alliance_treasury_withdraw'),
    path('alliances/<int:alliance_id>/treasury/upgrade/', views.alliance_treasury_upgrade, name='alliance_treasury_upgrade'),
    path('alliances/<int:alliance_id>/chat/', views.alliance_chat, name='alliance_chat'),
    path('alliances/<int:alliance_id>/chat/send/', views.alliance_chat_send, name='alliance_chat_send'),
    path('alliances/<int:alliance_id>/treaties/', views.alliance_treaties_list, name='alliance_treaties_list'),
    path('alliances/<int:alliance_id>/treaty/create/', views.alliance_treaty_create, name='alliance_treaty_create'),
    path('alliances/treaty/<int:treaty_id>/respond/', views.alliance_treaty_respond, name='alliance_treaty_respond'),

    # Логи взломов
    path('hack/logs/', views.hack_logs, name='hack_logs'),
    path('hack/logs/<int:log_id>/counter/', views.counter_attack, name='counter_attack'),

    # Экспорт / импорт
    path('export/', views.export_data, name='export_data'),
    path('import/', views.import_data, name='import_data'),
]