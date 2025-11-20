from __future__ import annotations

import re
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import DecimalField, PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional, ValidationError


class LoginForm(FlaskForm):
    identifier = StringField("Benutzername oder E-Mail", validators=[DataRequired(), Length(max=120)])
    password = PasswordField("Passwort", validators=[DataRequired()])
    submit = SubmitField("Login")


class StrongPassword:
    def __init__(self, message: str | None = None):
        self.message = message or "Passwort muss mindestens 6 Zeichen lang sein und Grossbuchstaben, Zahl sowie Sonderzeichen enthalten."

    def __call__(self, _form, field):
        value = field.data or ""
        if len(value) < 6:
            raise ValidationError(self.message)
        if not re.search(r"[A-Z]", value):
            raise ValidationError(self.message)
        if not re.search(r"[0-9]", value):
            raise ValidationError(self.message)
        if not re.search(r"[^\w\s]", value):
            raise ValidationError(self.message)


class RegistrationForm(FlaskForm):
    username = StringField("Benutzername", validators=[DataRequired(), Length(max=80)])
    email = StringField("E-Mail", validators=[DataRequired(), Email(), Length(max=120)])
    full_name = StringField("Name", validators=[DataRequired(), Length(max=120)])
    phone_number = StringField("Telefon", validators=[Optional(), Length(max=50)])
    password = PasswordField(
        "Passwort",
        validators=[DataRequired(), Length(min=6), StrongPassword()],
    )
    confirm_password = PasswordField("Passwort wiederholen", validators=[DataRequired(), EqualTo("password")])
    verification_code = StringField(
        "Verifizierungscode",
        validators=[DataRequired(), Length(max=64)],
        render_kw={"autocomplete": "off"},
    )
    submit = SubmitField("Registrieren")


class ListingForm(FlaskForm):
    title = StringField("Titel", validators=[DataRequired(), Length(max=140)])
    description = TextAreaField("Beschreibung", validators=[DataRequired()])
    category = SelectField(
        "Kategorie",
        validators=[DataRequired()],
        choices=[],
        validate_choice=False,
    )
    price = DecimalField("Preis (EUR)", validators=[Optional()], places=2)
    wero_payment_reference = StringField("Wero Referenz", validators=[Optional(), Length(max=140)])
    status = SelectField("Status", validators=[DataRequired()], choices=[])
    image = FileField("Artikelbild", validators=[Optional(), FileAllowed(["jpg", "jpeg", "png", "gif", "webp"])])
    submit = SubmitField("Speichern")


class EmptyForm(FlaskForm):
    submit = SubmitField("Absenden")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Aktuelles Passwort", validators=[DataRequired()])
    new_password = PasswordField(
        "Neues Passwort",
        validators=[DataRequired(), Length(min=6), StrongPassword()],
    )
    confirm_new_password = PasswordField(
        "Neues Passwort bestaetigen",
        validators=[DataRequired(), EqualTo("new_password")],
    )
    submit = SubmitField("Passwort aktualisieren")
