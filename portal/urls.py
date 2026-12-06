from django.urls import path

from . import api_views, views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('admin-dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path(
        'admin-dashboard/items/<int:pk>/action/',
        views.admin_item_action,
        name='admin_item_action',
    ),
    path(
        'admin-dashboard/claims/<int:pk>/action/',
        views.admin_claim_action,
        name='admin_claim_action',
    ),
    path(
        'admin-dashboard/users/<int:pk>/role/',
        views.admin_user_role_update,
        name='admin_user_role_update',
    ),
    path('items/', views.item_list, name='item_list'),
    path('items/create/', views.item_create, name='item_create'),
    path('items/<int:pk>/', views.item_detail, name='item_detail'),
    path('items/<int:pk>/comments/', views.item_comment_create, name='item_comment_create'),
    path('comments/<int:pk>/delete/', views.item_comment_delete, name='item_comment_delete'),
    path('items/<int:pk>/edit/', views.item_update, name='item_update'),
    path('items/<int:pk>/delete/', views.item_delete, name='item_delete'),
    path('claims/<int:pk>/status/', views.claim_update_status, name='claim_update_status'),
    path('api/items/', api_views.api_items, name='api_items'),
    path('api/items/<int:pk>/', api_views.api_item_detail, name='api_item_detail'),
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('forgot-password/', views.forgot_password_request, name='forgot_password'),
    path('forgot-password/verify/', views.forgot_password_verify, name='forgot_password_verify'),
    path('forgot-password/reset/', views.forgot_password_reset, name='forgot_password_reset'),
]
