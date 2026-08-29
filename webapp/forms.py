from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User

from .models import Feedback


class RegisterForm(forms.Form):
    email = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True, "placeholder": "you@example.com"}))
    password = forms.CharField(label="Пароль", widget=forms.PasswordInput(attrs={"placeholder": "Минимум 8 символов"}), min_length=8)

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if User.objects.filter(username=email).exists():
            raise forms.ValidationError("Этот email уже зарегистрирован. Попробуй войти.")
        return email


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
