from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User

from .models import Feedback


class RegisterForm(forms.Form):
    name = forms.CharField(
        label="Ваше имя",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "placeholder": "Как к вам обращаться?",
                "autocomplete": "name",
            }
        ),
    )

    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "placeholder": "name@example.com",
                "autocomplete": "email",
            }
        ),
    )

    password = forms.CharField(
        label="Пароль",
        min_length=8,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Минимум 8 символов",
                "autocomplete": "new-password",
            }
        ),
    )

    password_repeat = forms.CharField(
        label="Повторите пароль",
        min_length=8,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Введите пароль ещё раз",
                "autocomplete": "new-password",
            }
        ),
    )

    terms = forms.BooleanField(
        required=True,
        label="Я согласен с Условиями использования и Политикой конфиденциальности",
        error_messages={
            "required": "Необходимо принять условия использования и политику конфиденциальности."
        },
    )

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()

        if User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError(
                "Этот email уже зарегистрирован. Попробуйте войти."
            )

        return email

    def clean(self):
        cleaned_data = super().clean()

        password = cleaned_data.get("password")
        password_repeat = cleaned_data.get("password_repeat")

        if password and password_repeat and password != password_repeat:
            self.add_error("password_repeat", "Пароли не совпадают.")

        return cleaned_data


class EmailLoginForm(AuthenticationForm):
    """Django ждёт поле 'username', но мы показываем его пользователю как email —
    сам email и хранится в username, так что переименовывать поле в базе не нужно."""
    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True}))


class FeedbackForm(forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ["name", "email", "message"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Как к тебе обращаться (необязательно)"}),
            "email": forms.EmailInput(attrs={"placeholder": "Email для ответа (необязательно)"}),
            "message": forms.Textarea(attrs={"placeholder": "Что понравилось, что сломалось, чего не хватает…", "rows": 5}),
        }
        labels = {"name": "Имя", "email": "Email", "message": "Сообщение"}
