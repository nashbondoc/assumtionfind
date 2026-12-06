from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone

from .backends import is_allowed_ua_email
from .models import ClaimRequest, ItemComment, LostFoundItem

UA_LOGIN_DOMAIN_ERROR = 'Only official @ua.edu.ph email addresses are allowed to sign in.'
UA_REGISTER_DOMAIN_ERROR = 'Only official @ua.edu.ph email addresses are allowed to register.'


class LoginForm(forms.Form):
    email = forms.EmailField(
        label='UA Email Address',
        widget=forms.EmailInput(
            attrs={
                'id': 'id_email',
                'class': 'form-control',
                'placeholder': 'name@ua.edu.ph',
                'autocomplete': 'email',
                'autofocus': True,
            }
        ),
        error_messages={
            'required': 'Please enter your @ua.edu.ph email address.',
            'invalid': UA_LOGIN_DOMAIN_ERROR,
        },
    )
    password = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_password',
                'class': 'form-control',
                'placeholder': 'Enter your password',
                'autocomplete': 'current-password',
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not is_allowed_ua_email(email):
            raise forms.ValidationError(UA_LOGIN_DOMAIN_ERROR)
        return email

    def clean(self):
        cleaned_data = super().clean()
        email = cleaned_data.get('email')
        password = cleaned_data.get('password')

        if email and password:
            self.user_cache = authenticate(
                self.request,
                email=email,
                password=password,
            )
            if self.user_cache is None:
                raise forms.ValidationError(
                    'Invalid @ua.edu.ph email address or password. Please try again.'
                )
        return cleaned_data

    def get_user(self):
        return self.user_cache


class RegisterForm(UserCreationForm):
    email = forms.EmailField(
        label='UA Email Address',
        required=True,
        widget=forms.EmailInput(
            attrs={
                'id': 'id_email',
                'class': 'form-control',
                'placeholder': 'name@ua.edu.ph',
                'autocomplete': 'email',
                'autofocus': True,
            }
        ),
        error_messages={
            'required': 'An official @ua.edu.ph email address is required.',
            'invalid': UA_REGISTER_DOMAIN_ERROR,
        },
    )
    first_name = forms.CharField(
        label='First Name',
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={
                'id': 'id_first_name',
                'class': 'form-control',
                'placeholder': 'First name (optional)',
            }
        ),
    )
    last_name = forms.CharField(
        label='Last Name',
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={
                'id': 'id_last_name',
                'class': 'form-control',
                'placeholder': 'Last name (optional)',
            }
        ),
    )
    password1 = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_password1',
                'class': 'form-control',
                'placeholder': 'Create a password',
                'autocomplete': 'new-password',
            }
        ),
    )
    password2 = forms.CharField(
        label='Confirm Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_password2',
                'class': 'form-control',
                'placeholder': 'Re-enter your password',
                'autocomplete': 'new-password',
            }
        ),
    )

    class Meta:
        model = User
        fields = ('email', 'first_name', 'last_name', 'password1', 'password2')

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not is_allowed_ua_email(email):
            raise forms.ValidationError(UA_REGISTER_DOMAIN_ERROR)
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                'An account with this @ua.edu.ph email address already exists.'
            )
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        normalized_email = self.cleaned_data['email'].strip().lower()
        user.email = normalized_email

        # Derive internal Django User.username automatically from email
        base_username = normalized_email[:150]
        candidate = base_username
        counter = 1
        while User.objects.filter(username__iexact=candidate).exists():
            suffix = f'_{counter}'
            candidate = f'{base_username[:150 - len(suffix)]}{suffix}'
            counter += 1
        user.username = candidate

        if commit:
            user.save()
        return user


class LostFoundItemForm(forms.ModelForm):
    class Meta:
        model = LostFoundItem
        fields = [
            'title',
            'category',
            'report_type',
            'status',
            'location',
            'date_reported',
            'description',
            'verification_hint',
            'image',
        ]
        widgets = {
            'title': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'e.g. Black Leather Wallet, UA Student ID',
                }
            ),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'report_type': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'location': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'e.g. UA Library, Main Canteen, Building A',
                }
            ),
            'date_reported': forms.DateInput(
                attrs={
                    'class': 'form-control',
                    'type': 'date',
                }
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 4,
                    'placeholder': 'Provide key details such as color, brand, and where the item was found or lost.',
                }
            ),
            'verification_hint': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'Question or detail only the real owner would know',
                }
            ),
            'image': forms.ClearableFileInput(
                attrs={
                    'class': 'form-control',
                    'accept': 'image/*',
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].empty_label = 'Select a category'
        if not self.instance.pk:
            self.fields['date_reported'].initial = timezone.localdate()
            self.fields['status'].initial = LostFoundItem.STATUS_UNCLAIMED
        if user is not None and not (user.is_staff or user.is_superuser):
            self.fields.pop('status', None)

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if len(title) < 3:
            raise forms.ValidationError('Item title must be at least 3 characters long.')
        return title

    def clean_location(self):
        location = (self.cleaned_data.get('location') or '').strip()
        if len(location) < 2:
            raise forms.ValidationError('Please enter a valid campus location.')
        return location

    def clean_date_reported(self):
        date_reported = self.cleaned_data.get('date_reported')
        if date_reported and date_reported > timezone.localdate():
            raise forms.ValidationError('Date reported cannot be in the future.')
        return date_reported

    def clean_description(self):
        description = (self.cleaned_data.get('description') or '').strip()
        if len(description) < 10:
            raise forms.ValidationError('Please provide at least 10 characters describing the item.')
        return description

    def clean_verification_hint(self):
        hint = (self.cleaned_data.get('verification_hint') or '').strip()
        if len(hint) < 5:
            raise forms.ValidationError('Verification hint must be at least 5 characters long.')
        return hint

    def clean_image(self):
        image = self.cleaned_data.get('image')
        if image and hasattr(image, 'size') and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError('Image file size must not exceed 5 MB.')
        return image


class ClaimRequestForm(forms.ModelForm):
    class Meta:
        model = ClaimRequest
        fields = ['proof_description']
        labels = {
            'proof_description': 'Proof of Ownership',
        }
        widgets = {
            'proof_description': forms.Textarea(
                attrs={
                    'id': 'id_proof_description',
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Answer the verification hint and describe distinguishing details to prove ownership...',
                }
            ),
        }

    def clean_proof_description(self):
        proof = (self.cleaned_data.get('proof_description') or '').strip()
        if len(proof) < 10:
            raise forms.ValidationError(
                'Please provide at least 10 characters explaining your proof of ownership.'
            )
        return proof


class ItemCommentForm(forms.ModelForm):
    class Meta:
        model = ItemComment
        fields = ['message']
        labels = {
            'message': 'Comment / Inquiry',
        }
        widgets = {
            'message': forms.Textarea(
                attrs={
                    'id': 'id_comment_message',
                    'class': 'form-control',
                    'rows': 2,
                    'placeholder': 'Ask a question or share identifying details about this item...',
                }
            ),
        }

    def clean_message(self):
        message = (self.cleaned_data.get('message') or '').strip()
        if len(message) < 3:
            raise forms.ValidationError('Comment must be at least 3 characters long.')
        return message


class ForgotPasswordRequestForm(forms.Form):
    email = forms.EmailField(
        label='UA Email Address',
        widget=forms.EmailInput(
            attrs={
                'id': 'id_email',
                'class': 'form-control',
                'placeholder': 'name@ua.edu.ph',
                'autocomplete': 'email',
                'autofocus': True,
            }
        ),
        error_messages={
            'required': 'Please enter your official @ua.edu.ph email address.',
            'invalid': 'Only official @ua.edu.ph email addresses are allowed.',
        },
    )

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not is_allowed_ua_email(email):
            raise forms.ValidationError('Only official @ua.edu.ph email addresses are allowed.')
        return email


class ForgotPasswordVerifyForm(forms.Form):
    code = forms.CharField(
        label='6-Digit Verification Code',
        max_length=12,
        widget=forms.TextInput(
            attrs={
                'id': 'id_otp_code',
                'class': 'form-control text-center fw-bold fs-4',
                'placeholder': '000000',
                'inputmode': 'numeric',
                'autocomplete': 'one-time-code',
                'maxlength': '6',
                'style': 'letter-spacing: 0.45em;',
                'autofocus': True,
            }
        ),
    )

    def clean_code(self):
        raw_code = (self.cleaned_data.get('code') or '').strip()
        digits = ''.join(raw_code.split())
        if len(digits) != 6 or not digits.isdigit():
            raise forms.ValidationError('Please enter a valid 6-digit numeric verification code.')
        return digits


class ForgotPasswordResetForm(forms.Form):
    new_password1 = forms.CharField(
        label='New Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_new_password1',
                'class': 'form-control',
                'placeholder': 'Enter your new password',
                'autocomplete': 'new-password',
                'autofocus': True,
            }
        ),
    )
    new_password2 = forms.CharField(
        label='Confirm New Password',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'id': 'id_new_password2',
                'class': 'form-control',
                'placeholder': 'Re-enter your new password',
                'autocomplete': 'new-password',
            }
        ),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_new_password1(self):
        password = self.cleaned_data.get('new_password1')
        if password:
            validate_password(password, user=self.user)
        return password

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('new_password1')
        password2 = cleaned_data.get('new_password2')
        if password1 and password2 and password1 != password2:
            self.add_error('new_password2', 'The two password fields did not match.')
        return cleaned_data
