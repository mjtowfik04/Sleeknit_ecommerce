
from rest_framework.routers import DefaultRouter

from .views import AdminReviewViewSet, ReviewViewSet

router = DefaultRouter()

router.register(
    "reviews",
    ReviewViewSet,
    basename="reviews"
)

router.register(
    "admin-api/reviews",
    AdminReviewViewSet,
    basename="admin-review"
)

urlpatterns = router.urls
