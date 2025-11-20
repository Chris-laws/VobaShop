from __future__ import annotations

import base64
import io
import json
import os
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from PIL import Image, UnidentifiedImageError
from sqlalchemy import or_
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
import qrcode

from config import config_by_name
from forms import ChangePasswordForm, EmptyForm, ListingForm, LoginForm, RegistrationForm


db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message_category = "warning"
csrf = CSRFProtect()
limiter = Limiter(get_remote_address, default_limits=["200 per day", "60 per hour"])

CATEGORY_CONFIG_PATH = Path(__file__).with_name("categories.json")
DEFAULT_CATEGORIES = [
    "Veranstaltungen & Tickets",
    "Elektronik",
    "Moebel",
    "Fahrzeuge",
    "Haushalt",
    "Freizeit & Sport",
    "Buerobedarf",
    "Dienstleistungen",
    "Sonstiges",
]


def load_categories() -> list[str]:
    if CATEGORY_CONFIG_PATH.exists():
        try:
            data = json.loads(CATEGORY_CONFIG_PATH.read_text(encoding="utf-8"))
            categories = list(data.get("regular", []))
            if not categories:
                return DEFAULT_CATEGORIES.copy()
            return categories
        except (OSError, json.JSONDecodeError):
            return DEFAULT_CATEGORIES.copy()
    return DEFAULT_CATEGORIES.copy()


CATEGORIES = load_categories()
LISTING_STATUSES = ["Aktiv", "Reserviert", "Verkauft"]
STATUS_BADGES = {
    "Aktiv": "bg-success",
    "Reserviert": "bg-warning text-dark",
    "Verkauft": "bg-secondary",
}
SORT_CHOICES = [
    ("newest", "Neueste zuerst"),
    ("price_asc", "Preis aufsteigend"),
    ("price_desc", "Preis absteigend"),
    ("oldest", "Aelteste zuerst"),
]


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    phone_number = db.Column(db.String(50))
    password_hash = db.Column(db.String(255), nullable=False)
    email_verified = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    listings = db.relationship(
        "Listing",
        backref="owner",
        lazy=True,
        cascade="all, delete-orphan",
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)


class Listing(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(140), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    category = db.Column(db.String(80), nullable=False)
    wero_payment_reference = db.Column(db.String(140))
    image_filename = db.Column(db.String(255))
    status = db.Column(db.String(40), nullable=False, default="Aktiv")
    event_date = db.Column(db.DateTime)
    event_location = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


SORT_ORDER_MAP = {
    "newest": lambda: Listing.created_at.desc(),
    "oldest": lambda: Listing.created_at.asc(),
    "price_asc": lambda: Listing.price.asc(),
    "price_desc": lambda: Listing.price.desc(),
}


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__)
    config_name = config_name or os.environ.get("VOBA_SHOP_CONFIG", "development")
    if config_name not in config_by_name:
        raise RuntimeError(f"Unknown config '{config_name}'")
    app.config.from_object(config_by_name[config_name])
    validate_required_settings(app)
    normalize_sqlite_uri(app)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.storage_uri = app.config.get("RATELIMIT_STORAGE_URI", "memory://")
    limiter.init_app(app)
    app.jinja_env.globals.update(format_price=format_price)

    register_routes(app)

    with app.app_context():
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
        db.create_all()

    return app


@login_manager.user_loader
def load_user(user_id: str) -> User | None:  # pragma: no cover
    return User.query.get(int(user_id))


def register_routes(app: Flask) -> None:
    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        categories = list(CATEGORIES)
        if "Veranstaltungen & Tickets" not in categories:
            categories.insert(0, "Veranstaltungen & Tickets")
        return {
            "categories": categories,
            "listing_statuses": LISTING_STATUSES,
            "listing_image_url": listing_image_url,
            "listing_status_badge": listing_status_badge,
            "format_price": format_price,
            "sort_options": SORT_CHOICES,
        }

    @app.route("/")
    def index():
        search_term = (request.args.get("q") or "").strip()
        selected_category = request.args.get("category", "all")
        status_filter = request.args.get("status", "all")
        min_price_input = (request.args.get("min_price") or "").strip()
        max_price_input = (request.args.get("max_price") or "").strip()
        sort_option = request.args.get("sort", "newest")
        page = max(request.args.get("page", default=1, type=int), 1)

        min_price, min_invalid = parse_price_filter(min_price_input)
        max_price, max_invalid = parse_price_filter(max_price_input)
        if min_invalid:
            flash("Ungueltiger Mindestpreis.", "danger")
        if max_invalid:
            flash("Ungueltiger Hoechstpreis.", "danger")
        if min_price is not None and max_price is not None and min_price > max_price:
            flash("Mindestpreis darf nicht groesser als Hoechstpreis sein.", "danger")
            max_price = None

        query = apply_listing_filters(
            Listing.query,
            search_term,
            selected_category,
            status_filter,
            min_price,
            max_price,
        )
        order_clause = SORT_ORDER_MAP.get(sort_option, SORT_ORDER_MAP["newest"])()
        query = query.order_by(order_clause)

        per_page = current_app.config.get("ITEMS_PER_PAGE", 12)
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        listings = pagination.items
        base_args = dict(
            category=selected_category,
            status=status_filter,
            min_price=min_price_input,
            max_price=max_price_input,
            q=search_term,
            sort=sort_option,
        )
        pagination_links = [
            (number, url_for(request.endpoint, page=number, **base_args), number == pagination.page)
            for number in pagination.iter_pages(left_edge=1, right_edge=1, left_current=2, right_current=2)
        ]
        pagination_prev_url = (
            url_for(request.endpoint, page=pagination.prev_num, **base_args)
            if pagination.has_prev
            else None
        )
        pagination_next_url = (
            url_for(request.endpoint, page=pagination.next_num, **base_args)
            if pagination.has_next
            else None
        )
        action_form = EmptyForm()
        return render_template(
            "listings.html",
            listings=listings,
            selected_category=selected_category,
            selected_status=status_filter,
            search_term=search_term,
            min_price_value=min_price_input,
            max_price_value=max_price_input,
            sort_option=sort_option,
            active_filter_count=count_active_filters(
                selected_category,
                status_filter,
                min_price_input,
                max_price_input,
                search_term,
            ),
            pagination=pagination,
            pagination_links=pagination_links,
            pagination_prev_url=pagination_prev_url,
            pagination_next_url=pagination_next_url,
            action_form=action_form,
            page=page,
            owner_view=False,
        )

    @app.route("/register", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("index"))

        form = RegistrationForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            email = form.email.data.lower()
            full_name = form.full_name.data.strip()
            phone_number = (form.phone_number.data or "").strip()
            verification_code = (form.verification_code.data or "").strip()
            expected_code = (current_app.config.get("REGISTRATION_VERIFICATION_CODE") or "").strip()

            if User.query.filter(
                or_(User.username == username, User.email == email)
            ).first():
                flash("Benutzername oder E-Mail ist bereits vergeben.", "danger")
            elif expected_code and verification_code.lower() != expected_code.lower():
                flash("Verifizierungscode ist ungueltig.", "danger")
            else:
                user = User(
                    username=username,
                    email=email,
                    full_name=full_name,
                    phone_number=phone_number,
                    email_verified=True,
                )
                user.set_password(form.password.data)
                db.session.add(user)
                db.session.commit()
                flash(
                    "Registrierung erfolgreich verifiziert. Sie koennen sich nun anmelden.",
                    "success",
                )
                return redirect(url_for("login"))

        verification_hint = None
        expected_code = (current_app.config.get("REGISTRATION_VERIFICATION_CODE") or "").strip()
        if current_app.debug and expected_code:
            verification_hint = expected_code
        return render_template("register.html", form=form, verification_hint=verification_hint)

    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))

        form = LoginForm()
        if form.validate_on_submit():
            identifier = form.identifier.data.strip()
            password = form.password.data or ""

            user = User.query.filter(
                or_(User.username == identifier, User.email == identifier.lower())
            ).first()

            if user and user.check_password(password):
                login_user(user)
                flash("Erfolgreich angemeldet.", "success")
                if not user.email_verified:
                    flash(
                        "E-Mail noch nicht bestaetigt - aktuell nur Platzhalter.",
                        "info",
                    )
                next_url = request.args.get("next")
                return redirect(next_url or url_for("index"))

            flash("Anmeldedaten konnten nicht verifiziert werden.", "danger")

        return render_template("login.html", form=form)

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("Sie wurden abgemeldet.", "info")
        return redirect(url_for("index"))

    @app.route("/verification")
    @login_required
    def verification_required():
        if current_user.email_verified:
            return redirect(url_for("index"))
        form = EmptyForm()
        return render_template("verification_required.html", form=form)

    @app.route("/verification/resend", methods=["POST"])
    @login_required
    @limiter.limit("3 per minute", methods=["POST"])
    def resend_verification():
        form = EmptyForm()
        if not form.validate_on_submit():
            abort(400)
        if current_user.email_verified:
            flash("Account wurde bereits bestaetigt.", "info")
        else:
            send_verification_email(current_user)
            flash("Bestaetigungslink erneut versendet.", "success")
        return redirect(url_for("verification_required"))

    @app.route("/verify/<token>")
    def verify_email(token: str):
        user_id = resolve_verification_token(token)
        if not user_id:
            flash("Verifizierungslink ist ungueltig oder abgelaufen.", "danger")
            return redirect(url_for("login"))

        user = User.query.get(user_id)
        if not user:
            flash("Der zugehoerige Account wurde nicht gefunden.", "danger")
            return redirect(url_for("register"))
        if user.email_verified:
            flash("Account ist bereits bestaetigt.", "info")
        else:
            user.email_verified = True
            db.session.commit()
            flash("E-Mail wurde bestaetigt. Sie koennen nun Inserate erstellen.", "success")

        if current_user.is_authenticated:
            return redirect(url_for("index"))
        return redirect(url_for("login"))

    @app.route("/listings/new", methods=["GET", "POST"])
    @verified_required
    def create_listing():
        form = ListingForm()
        populate_listing_form(form)
        if form.validate_on_submit():
            price_value, price_error = resolve_listing_price(form.category.data, form.price.data)
            if price_error:
                form.price.errors.append(price_error)
                flash(price_error, "danger")
                return render_template("listing_form.html", listing=None, form=form)
            listing = Listing(
                title=form.title.data.strip(),
                description=form.description.data.strip(),
                category=form.category.data,
                price=price_value,
                owner=current_user,
                wero_payment_reference=(form.wero_payment_reference.data or "").strip()
                or None,
                status=form.status.data,
                event_date=None,
                event_location=None,
            )
            image_filename = handle_image_upload(form.image.data)
            if image_filename is False:
                flash(
                    f"Bitte ein gueltiges Bild hochladen ({format_allowed_extensions()}).",
                    "danger",
                )
                return render_template("listing_form.html", listing=None, form=form)
            listing.image_filename = image_filename
            db.session.add(listing)
            db.session.commit()
            flash("Inserat wurde erstellt.", "success")
            return redirect(url_for("index"))
        elif request.method == "POST":
            current_app.logger.warning("Listing create errors: %s | data=%s", form.errors, request.form)
            if form.errors:
                for field_name, errors in form.errors.items():
                    label = getattr(getattr(form, field_name, None), "label", None)
                    label_text = label.text if label else field_name
                    for error in errors:
                        flash(f"{label_text}: {error}", "danger")
            else:
                flash("Bitte Titel, Beschreibung und gueltige Kategorie angeben.", "danger")

        return render_template("listing_form.html", listing=None, form=form)

    @app.route("/listings/<int:listing_id>")
    @verified_required
    def view_listing(listing_id: int):
        listing = Listing.query.get_or_404(listing_id)
        wero_qr_data = generate_wero_qr(listing)
        contact_form = EmptyForm()
        delete_form = EmptyForm()
        return render_template(
            "listing_detail.html",
            listing=listing,
            wero_qr_data=wero_qr_data,
            contact_form=contact_form,
            delete_form=delete_form,
        )

    @app.route("/listings/<int:listing_id>/edit", methods=["GET", "POST"])
    @verified_required
    def edit_listing(listing_id: int):
        listing = Listing.query.get_or_404(listing_id)
        ensure_owner(listing)

        form = ListingForm(obj=listing)
        populate_listing_form(form)
        if form.validate_on_submit():
            listing.title = form.title.data.strip()
            listing.description = form.description.data.strip()
            listing.category = form.category.data
            price_value, price_error = resolve_listing_price(form.category.data, form.price.data)
            if price_error:
                form.price.errors.append(price_error)
                flash(price_error, "danger")
                return render_template("listing_form.html", listing=listing, form=form)
            listing.price = price_value
            listing.status = form.status.data
            listing.wero_payment_reference = (
                form.wero_payment_reference.data or ""
            ).strip() or None
            image_file = form.image.data
            remove_image = request.form.get("remove_image")
            if remove_image:
                delete_listing_image(listing.image_filename)
                listing.image_filename = None
            new_filename = handle_image_upload(image_file)
            if new_filename is False:
                flash(
                    f"Bitte ein gueltiges Bild hochladen ({format_allowed_extensions()}).",
                    "danger",
                )
                return render_template("listing_form.html", listing=listing, form=form)
            if new_filename:
                delete_listing_image(listing.image_filename)
                listing.image_filename = new_filename
            db.session.commit()
            flash("Inserat wurde aktualisiert.", "success")
            return redirect(url_for("view_listing", listing_id=listing.id))
        elif request.method == "POST":
            current_app.logger.warning("Listing edit errors: %s | data=%s", form.errors, request.form)
            flash("Bitte Titel, Beschreibung und gueltige Kategorie angeben.", "danger")

        return render_template("listing_form.html", listing=listing, form=form)

    @app.route("/listings/<int:listing_id>/delete", methods=["POST"])
    @verified_required
    def delete_listing(listing_id: int):
        listing = Listing.query.get_or_404(listing_id)
        ensure_owner(listing)
        form = EmptyForm()
        if not form.validate_on_submit():
            abort(400)
        delete_listing_image(listing.image_filename)
        db.session.delete(listing)
        db.session.commit()
        flash("Inserat wurde entfernt.", "info")
        return redirect(url_for("index"))

    @app.route("/listings/<int:listing_id>/contact", methods=["POST"])
    @verified_required
    @limiter.limit("3 per minute", methods=["POST"])
    def contact_owner(listing_id: int):
        listing = Listing.query.get_or_404(listing_id)
        form = EmptyForm()
        if not form.validate_on_submit():
            abort(400)
        subject = f"Anfrage zu Ihrem Inserat '{listing.title}'"
        body = (
            f"Interessent: {current_user.full_name} ({current_user.email})\n"
            "Nachricht: Bitte um Kontaktaufnahme ueber VobaShop."
        )
        send_email(listing.owner.email, subject, body)
        flash("Kontaktanfrage wurde registriert. Kontaktdaten siehe unten.", "success")
        return redirect(url_for("view_listing", listing_id=listing.id))

    @app.route("/my-listings")
    @verified_required
    def my_listings():
        search_term = (request.args.get("q") or "").strip()
        selected_category = request.args.get("category", "all")
        status_filter = request.args.get("status", "all")
        min_price_input = (request.args.get("min_price") or "").strip()
        max_price_input = (request.args.get("max_price") or "").strip()
        sort_option = request.args.get("sort", "newest")
        page = max(request.args.get("page", default=1, type=int), 1)

        min_price, min_invalid = parse_price_filter(min_price_input)
        max_price, max_invalid = parse_price_filter(max_price_input)
        if min_invalid:
            flash("Ungueltiger Mindestpreis.", "danger")
            min_price = None
        if max_invalid:
            flash("Ungueltiger Hoechstpreis.", "danger")
            max_price = None
        if min_price is not None and max_price is not None and min_price > max_price:
            flash("Mindestpreis darf nicht groesser als Hoechstpreis sein.", "danger")
            max_price = None

        query = apply_listing_filters(
            Listing.query.filter(Listing.owner_id == current_user.id),
            search_term,
            selected_category,
            status_filter,
            min_price,
            max_price,
        )
        order_clause = SORT_ORDER_MAP.get(sort_option, SORT_ORDER_MAP["newest"])()
        query = query.order_by(order_clause)
        per_page = current_app.config.get("ITEMS_PER_PAGE", 12)
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        base_args = dict(
            category=selected_category,
            status=status_filter,
            min_price=min_price_input,
            max_price=max_price_input,
            q=search_term,
            sort=sort_option,
        )
        pagination_links = [
            (number, url_for(request.endpoint, page=number, **base_args), number == pagination.page)
            for number in pagination.iter_pages(left_edge=1, right_edge=1, left_current=2, right_current=2)
        ]
        pagination_prev_url = (
            url_for(request.endpoint, page=pagination.prev_num, **base_args)
            if pagination.has_prev
            else None
        )
        pagination_next_url = (
            url_for(request.endpoint, page=pagination.next_num, **base_args)
            if pagination.has_next
            else None
        )
        action_form = EmptyForm()
        return render_template(
            "listings.html",
            listings=pagination.items,
            selected_category=selected_category,
            selected_status=status_filter,
            search_term=search_term,
            min_price_value=min_price_input,
            max_price_value=max_price_input,
            sort_option=sort_option,
            active_filter_count=count_active_filters(
                selected_category,
                status_filter,
                min_price_input,
                max_price_input,
                search_term,
            ),
            pagination=pagination,
            pagination_links=pagination_links,
            pagination_prev_url=pagination_prev_url,
            pagination_next_url=pagination_next_url,
            action_form=action_form,
            page=page,
            owner_view=True,
        )

    @app.route("/settings/password", methods=["GET", "POST"])
    @login_required
    def change_password():
        form = ChangePasswordForm()
        if form.validate_on_submit():
            if not current_user.check_password(form.current_password.data or ""):
                form.current_password.errors.append("Aktuelles Passwort ist nicht korrekt.")
                flash("Aktuelles Passwort ist nicht korrekt.", "danger")
                return render_template("change_password.html", form=form)
            current_user.set_password(form.new_password.data)
            db.session.commit()
            send_password_change_notification(current_user)
            flash("Passwort wurde aktualisiert.", "success")
            return redirect(url_for("index"))
        return render_template("change_password.html", form=form)


def populate_listing_form(form: ListingForm) -> None:
    form.category.choices = [(c, c) for c in CATEGORIES]
    form.status.choices = [(s, s) for s in LISTING_STATUSES]
    if not form.status.data:
        form.status.data = LISTING_STATUSES[0]


def parse_price(value: str | Decimal | None) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    cleaned = str(value).replace(",", ".").strip()
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_price_filter(raw_value: str) -> tuple[Decimal | None, bool]:
    price = parse_price(raw_value)
    if price is None and raw_value.strip():
        return None, True
    return price, False


def allowed_file(filename: str) -> bool:
    extension = os.path.splitext(filename)[1].lower().lstrip(".")
    return extension in current_app.config.get("ALLOWED_IMAGE_EXTENSIONS", set())


def handle_image_upload(file_storage) -> str | bool | None:
    if not file_storage or not file_storage.filename:
        return None
    if not allowed_file(file_storage.filename):
        return False
    try:
        image = Image.open(file_storage)
        image.verify()
    except UnidentifiedImageError:
        return False
    finally:
        file_storage.stream.seek(0)
    extension = os.path.splitext(file_storage.filename)[1].lower()
    filename = f"{uuid.uuid4().hex}{extension}"
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)
    filepath = upload_folder / secure_filename(filename)
    file_storage.save(filepath)
    return filepath.name


def delete_listing_image(filename: str | None) -> None:
    if not filename:
        return
    path = Path(current_app.config["UPLOAD_FOLDER"]) / filename
    if path.exists():
        path.unlink(missing_ok=True)


def listing_image_url(listing: Listing) -> str | None:
    if not listing.image_filename:
        return None
    return url_for("static", filename=f"uploads/{listing.image_filename}")


def listing_status_badge(status: str) -> str:
    return STATUS_BADGES.get(status, "bg-secondary")


def format_price(value: Decimal | str | None) -> str:
    if value is None:
        return "0,00"
    if not isinstance(value, Decimal):
        try:
            value = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return "0,00"
    quantized = value.quantize(Decimal("0.01"))
    formatted = f"{quantized:,.2f}"
    formatted = formatted.replace(",", "X").replace(".", ",").replace("X", ".")
    return formatted


def count_active_filters(
    selected_category: str,
    status_filter: str,
    min_price_input: str,
    max_price_input: str,
    search_term: str,
) -> int:
    count = 0
    if status_filter in LISTING_STATUSES:
        count += 1
    if min_price_input.strip():
        count += 1
    if max_price_input.strip():
        count += 1
    if search_term:
        count += 1
    return count


def apply_listing_filters(
    query,
    search_term: str,
    selected_category: str,
    status_filter: str,
    min_price: Decimal | None,
    max_price: Decimal | None,
):
    if selected_category in CATEGORIES:
        query = query.filter(Listing.category == selected_category)
    if status_filter in LISTING_STATUSES:
        query = query.filter(Listing.status == status_filter)
    if search_term:
        like_term = f"%{search_term}%"
        query = query.filter(
            or_(Listing.title.ilike(like_term), Listing.description.ilike(like_term))
        )
    if min_price is not None:
        query = query.filter(Listing.price >= min_price)
    if max_price is not None:
        query = query.filter(Listing.price <= max_price)
    return query


def ensure_owner(listing: Listing) -> None:
    if listing.owner_id != current_user.id:
        abort(403)


def generate_verification_token(user_id: int) -> str:
    serializer = URLSafeTimedSerializer(
        secret_key=current_app.config["SECRET_KEY"],
        salt="vobashop-email-verification",
    )
    return serializer.dumps({"user_id": user_id})


def resolve_verification_token(token: str, max_age: int = 60 * 60 * 24 * 3) -> int | None:
    serializer = URLSafeTimedSerializer(
        secret_key=current_app.config["SECRET_KEY"],
        salt="vobashop-email-verification",
    )
    try:
        data = serializer.loads(token, max_age=max_age)
        return int(data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError):
        return None


def send_verification_email(user: User) -> None:
    token = generate_verification_token(user.id)
    verify_url = url_for("verify_email", token=token, _external=True)
    subject = "VobaShop Account bestaetigen"
    body = (
        f"Hallo {user.full_name},\n\n"
        "bitte bestaetige deine E-Mail-Adresse, um VobaShop vollstaendig zu nutzen:\n"
        f"{verify_url}\n\n"
        "Der Link ist drei Tage gueltig."
    )
    send_email(user.email, subject, body)


def send_password_change_notification(user: User) -> None:
    subject = "Passwort wurde aktualisiert (Platzhalter)"
    body = (
        f"Hallo {user.full_name},\n\n"
        "dies ist eine Platzhalter-Nachricht fuer die Passwortaenderung.\n"
        "Der tatsaechliche Mailversand ist noch nicht implementiert."
    )
    send_email(user.email, subject, body)


def build_wero_payload(listing: Listing) -> str | None:
    if not listing.wero_payment_reference:
        return None
    return "|".join(
        [
            "WERO",
            listing.owner.full_name,
            str(listing.price),
            listing.title,
            listing.wero_payment_reference,
            listing.owner.email,
        ]
    )


def generate_wero_qr(listing: Listing) -> str | None:
    payload = build_wero_payload(listing)
    if not payload:
        return None
    image = qrcode.make(payload)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def send_email(recipient: str, subject: str, body: str) -> None:
    current_app.logger.info("Send email placeholder -> %s | %s", recipient, subject)
    current_app.logger.debug(body)


def verified_required(view_func: Callable):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        # Hinweis: Sobald ein echter Mail-Service vorhanden ist, kann die
        # Verifizierungspflicht wieder aktiviert werden. Dazu einfach die
        # folgenden Zeilen entkommentieren, damit unverifizierte Accounts
        # auf die Verifizierungsseite umgeleitet werden.
        # if not current_user.email_verified:
        #     flash("Bitte verifizieren Sie vor dem Inserieren Ihre E-Mail.", "warning")
        #     return redirect(url_for("verification_required"))
        return view_func(*args, **kwargs)

    return wrapper


def validate_required_settings(app: Flask) -> None:
    missing = [key for key in ("SECRET_KEY", "SQLALCHEMY_DATABASE_URI") if not app.config.get(key)]
    if missing:
        raise RuntimeError(f"Missing required configuration values: {', '.join(missing)}")


def normalize_sqlite_uri(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if uri.startswith("sqlite:///"):
        raw_path = uri.replace("sqlite:///", "", 1)
        if raw_path in (":memory:", ":memory"):
            return
        path_obj = Path(raw_path)
        if not path_obj.is_absolute():
            path_obj = (Path(app.root_path) / path_obj).resolve()
        else:
            path_obj = path_obj.resolve()
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{path_obj.as_posix()}"


def resolve_listing_price(category: str, raw_price: Decimal | str | None) -> tuple[Decimal | None, str | None]:
    price = raw_price if isinstance(raw_price, Decimal) else parse_price(raw_price)
    if price is None:
        current_app.logger.warning("Price missing for category %s", category)
        price = Decimal("0.00")
    if price < 0:
        return None, "Preis darf nicht negativ sein."
    return price.quantize(Decimal("0.01")), None


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
