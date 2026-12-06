from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from portal.models import Category, LostFoundItem


class Command(BaseCommand):
    help = 'Seeds initial users, categories, and sample Lost & Found items for UA AssumptionFind.'

    def handle(self, *args, **options):
        # 1. Seed Users (official @ua.edu.ph emails)
        admin_user = (
            User.objects.filter(email__iexact='admin@ua.edu.ph').first()
            or User.objects.filter(username='admin').first()
        )
        admin_created = admin_user is None
        if admin_created:
            admin_user = User(
                username='admin@ua.edu.ph',
                email='admin@ua.edu.ph',
                first_name='UA',
                last_name='Administrator',
            )
        admin_user.email = 'admin@ua.edu.ph'
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.is_active = True
        admin_user.set_password('Admin@2026')
        admin_user.save()
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if admin_created else 'Updated'} admin user: admin@ua.edu.ph"
            )
        )

        student_user = (
            User.objects.filter(email__iexact='student1@ua.edu.ph').first()
            or User.objects.filter(username='student1').first()
        )
        student_created = student_user is None
        if student_created:
            student_user = User(
                username='student1@ua.edu.ph',
                email='student1@ua.edu.ph',
                first_name='Juan',
                last_name='Dela Cruz',
            )
        student_user.email = 'student1@ua.edu.ph'
        student_user.is_active = True
        student_user.set_password('student123')
        student_user.save()
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if student_created else 'Updated'} student user: student1@ua.edu.ph"
            )
        )

        # 2. Seed Categories
        categories_data = [
            (
                'Electronics',
                'Smartphones, earphones, calculators, power banks, laptops, and chargers.',
            ),
            (
                'ID & Cards',
                'University IDs, library cards, ATM cards, and government-issued IDs.',
            ),
            (
                'Bags & Wallets',
                'Backpacks, tote bags, pouches, coin purses, and wallets.',
            ),
            (
                'Tumblers & Accessories',
                'Insulated tumblers, umbrellas, eyeglasses, watches, and jewelry.',
            ),
            (
                'Books & School Supplies',
                'Textbooks, notebooks, lab manuals, pencil cases, and drafting tools.',
            ),
        ]

        categories = {}
        for name, description in categories_data:
            category, created = Category.objects.get_or_create(
                name=name,
                defaults={'description': description},
            )
            categories[name] = category
            if created:
                self.stdout.write(self.style.SUCCESS(f'Created category: {name}'))

        # 3. Seed 6 Sample Lost & Found Items
        today = timezone.localdate()
        sample_items = [
            {
                'title': 'Wireless Earbuds in White Charging Case',
                'category': categories['Electronics'],
                'report_type': LostFoundItem.REPORT_TYPE_FOUND,
                'status': LostFoundItem.STATUS_UNCLAIMED,
                'location': 'UA Library',
                'date_reported': today - timedelta(days=5),
                'description': 'Found left on a study table near the 2nd floor reference section of the UA Library.',
                'verification_hint': 'Describe the protective silicone case color or engraving on the lid.',
                'reported_by': admin_user,
            },
            {
                'title': 'UA Student ID with Blue Lanyard',
                'category': categories['ID & Cards'],
                'report_type': LostFoundItem.REPORT_TYPE_FOUND,
                'status': LostFoundItem.STATUS_UNCLAIMED,
                'location': 'Gate 1 Guardhouse',
                'date_reported': today - timedelta(days=4),
                'description': 'Turned over to the duty security guard at Gate 1 Guardhouse during morning dismissal.',
                'verification_hint': 'Provide the full student number and academic program printed on the ID.',
                'reported_by': admin_user,
            },
            {
                'title': 'Black Leather Bifold Wallet',
                'category': categories['Bags & Wallets'],
                'report_type': LostFoundItem.REPORT_TYPE_LOST,
                'status': LostFoundItem.STATUS_UNCLAIMED,
                'location': 'Main Canteen',
                'date_reported': today - timedelta(days=3),
                'description': 'Misplaced near the lunch counter seating area at the Main Canteen around 12:30 PM.',
                'verification_hint': 'Name two specific cards or keepsakes kept inside the wallet.',
                'reported_by': student_user,
            },
            {
                'title': 'Navy Blue 32oz Insulated Tumbler',
                'category': categories['Tumblers & Accessories'],
                'report_type': LostFoundItem.REPORT_TYPE_FOUND,
                'status': LostFoundItem.STATUS_PENDING,
                'location': 'Building A',
                'date_reported': today - timedelta(days=2),
                'description': 'Found beside the front row seats in Room A-204, Building A after an afternoon lecture.',
                'verification_hint': 'Identify the brand and stickers placed near the base of the tumbler.',
                'reported_by': admin_user,
            },
            {
                'title': 'Scientific Calculator and Spiral Notebook',
                'category': categories['Books & School Supplies'],
                'report_type': LostFoundItem.REPORT_TYPE_FOUND,
                'status': LostFoundItem.STATUS_UNCLAIMED,
                'location': 'Archdiocesan Chapel',
                'date_reported': today - timedelta(days=1),
                'description': 'Found on the left-side pew (row 4) inside the Archdiocesan Chapel after the noon Mass.',
                'verification_hint': 'State the calculator model and the initials written inside the cover.',
                'reported_by': admin_user,
            },
            {
                'title': 'Dark Blue Canvas Backpack',
                'category': categories['Bags & Wallets'],
                'report_type': LostFoundItem.REPORT_TYPE_LOST,
                'status': LostFoundItem.STATUS_UNCLAIMED,
                'location': 'UA Library',
                'date_reported': today,
                'description': 'Left briefly near the bag deposit counter at the UA Library entrance.',
                'verification_hint': 'Describe the keychain attached to the front zipper pocket and books inside.',
                'reported_by': student_user,
            },
        ]

        created_items_count = 0
        for item_data in sample_items:
            _, created = LostFoundItem.objects.get_or_create(
                title=item_data['title'],
                location=item_data['location'],
                defaults=item_data,
            )
            if created:
                created_items_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Seeding complete! Categories: {Category.objects.count()}, '
                f'Items created this run: {created_items_count} (Total items: {LostFoundItem.objects.count()}).'
            )
        )

