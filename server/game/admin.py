from django.contrib import admin
from .models import (
    PlayerProfile, PlayerSite, SiteBlock, Design,
    ServiceOffer, HackOrder, MarketListing, ReputationLog,
    MarketingCampaign, LegalCase, Notification,
    Alliance, AllianceMember, AllianceWar,
    # NEW
    Auction, AuctionBid, SiteOrder, SiteRental, SiteTemplate,
    SiteAnalytics, RoleLevel, Achievement, PlayerAchievement,
    WorldEvent, AllianceTreasuryLog, AllianceMessage, AllianceTreaty,
    HackLog, DefenseUpgrade, SiteInsurance, SiteCollaborator,
)


@admin.register(PlayerProfile)
class PlayerProfileAdmin(admin.ModelAdmin):
    list_display = ('display_name', 'user', 'role', 'coins', 'reputation', 'site_count', 'subscription_tier', 'level')
    list_filter = ('role', 'subscription_tier')
    search_fields = ('display_name', 'user__username')


@admin.register(PlayerSite)
class PlayerSiteAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'player', 'level', 'traffic', 'defense', 'is_current', 'is_hacked_flag', 'seo_score', 'domain_name')
    list_filter = ('level', 'is_current')
    search_fields = ('title', 'player__display_name')

    def is_hacked_flag(self, obj):
        return obj.is_hacked()
    is_hacked_flag.short_description = 'Взломан'
    is_hacked_flag.boolean = True


@admin.register(Design)
class DesignAdmin(admin.ModelAdmin):
    list_display = ('title', 'author', 'style', 'quality', 'price', 'is_listed', 'is_sold')
    list_filter = ('style', 'is_listed', 'is_sold')
    search_fields = ('title', 'author__display_name')


@admin.register(HackOrder)
class HackOrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'customer', 'target_site', 'hacker', 'status', 'reward', 'penalty')
    list_filter = ('status', 'is_listed')


@admin.register(MarketListing)
class MarketListingAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'kind', 'seller', 'price', 'is_active', 'is_auction')
    list_filter = ('kind', 'is_active', 'is_auction')


@admin.register(LegalCase)
class LegalCaseAdmin(admin.ModelAdmin):
    list_display = ('id', 'lawyer', 'status', 'fee', 'deadline')
    list_filter = ('status',)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('id', 'profile', 'kind', 'title', 'is_read', 'created_at')
    list_filter = ('kind', 'is_read')


@admin.register(Alliance)
class AllianceAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'tag', 'leader', 'member_count', 'rating_display', 'treasury', 'level')
    search_fields = ('name', 'tag')

    def rating_display(self, obj):
        return obj.total_traffic()
    rating_display.short_description = 'Рейтинг (трафик)'


@admin.register(AllianceWar)
class AllianceWarAdmin(admin.ModelAdmin):
    list_display = ('id', 'alliance_a', 'alliance_b', 'status', 'started_at', 'ends_at', 'score_a_display', 'score_b_display')
    list_filter = ('status',)

    def score_a_display(self, obj):
        return obj.score_a()
    score_a_display.short_description = 'Счёт A'

    def score_b_display(self, obj):
        return obj.score_b()
    score_b_display.short_description = 'Счёт B'


@admin.register(Auction)
class AuctionAdmin(admin.ModelAdmin):
    list_display = ('id', 'listing', 'seller', 'start_price', 'current_bid', 'current_bidder', 'ends_at', 'is_active')
    list_filter = ('is_active',)


@admin.register(SiteOrder)
class SiteOrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'customer', 'programmer', 'budget', 'status', 'deadline')
    list_filter = ('status',)


@admin.register(SiteRental)
class SiteRentalAdmin(admin.ModelAdmin):
    list_display = ('id', 'site', 'landlord', 'tenant', 'price_per_day', 'is_active', 'ends_at')
    list_filter = ('is_active',)


@admin.register(SiteTemplate)
class SiteTemplateAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'category', 'is_system', 'uses')
    list_filter = ('category', 'is_system')


@admin.register(Achievement)
class AchievementAdmin(admin.ModelAdmin):
    list_display = ('key', 'name', 'icon', 'xp_reward', 'coins_reward')
    search_fields = ('key', 'name')


@admin.register(WorldEvent)
class WorldEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'kind', 'title', 'created_at')
    list_filter = ('kind',)


@admin.register(HackLog)
class HackLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'hacker', 'target_site', 'success', 'chance', 'created_at')
    list_filter = ('success',)


@admin.register(AllianceTreaty)
class AllianceTreatyAdmin(admin.ModelAdmin):
    list_display = ('id', 'alliance_a', 'alliance_b', 'kind', 'status', 'created_at')
    list_filter = ('kind', 'status')


admin.site.register(SiteBlock)
admin.site.register(ServiceOffer)
admin.site.register(ReputationLog)
admin.site.register(MarketingCampaign)
admin.site.register(AllianceMember)
admin.site.register(AuctionBid)
admin.site.register(SiteAnalytics)
admin.site.register(RoleLevel)
admin.site.register(PlayerAchievement)
admin.site.register(AllianceTreasuryLog)
admin.site.register(AllianceMessage)
admin.site.register(DefenseUpgrade)
admin.site.register(SiteInsurance)
admin.site.register(SiteCollaborator)