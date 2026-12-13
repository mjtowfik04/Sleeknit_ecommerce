# Sleeknit E-commerce API

A REST API for an e-commerce platform built with Django and Django REST Framework. It includes JWT authentication, email OTP verification, products, cart, orders, payments, reviews and wishlist, with interactive Swagger documentation.

## Features

- User registration with email OTP verification
- JWT authentication (login, token refresh, logout with token blacklist)
- Role-based users (customer, vendor, admin)
- Product catalog with categories and size/stock management
- Cart, orders, payments, reviews and wishlist
- Rate limiting (throttling) on sensitive endpoints
- Auto-generated API docs (Swagger UI and ReDoc)

## Tech Stack

- Python 3.13
- Django 6.1
- Django REST Framework
- djangorestframework-simplejwt
- drf-spectacular (Swagger / OpenAPI)
- python-decouple (environment variables)
- django-phonenumber-field
- SQLite (default database)

## Project Structure

```
Sleeknit_Project/
├── Sleeknit/      # Project settings and root URLs
├── users/         # Registration, OTP, login, profile
├── vendors/       # Vendor management
├── products/      # Categories, products, sizes
├── cart/          # Shopping cart
├── orders/        # Orders
├── payments/      # Payments
├── reviews/       # Product reviews
├── wishlist/      # Wishlist
├── manage.py
└── .env           # Local secrets (not committed)
```

## Getting Started

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd Sleeknit_Project
```

### 2. Create and activate a virtual environment

```bash
python -m venv env

# Windows (CMD / PowerShell)
env\Scripts\activate

# Windows (Git Bash)
source env/Scripts/activate

# macOS / Linux
source env/bin/activate
```

### 3. Install dependencies

```bash
pip install django djangorestframework djangorestframework-simplejwt drf-spectacular python-decouple django-phonenumber-field phonenumbers
```

Or, if a `requirements.txt` exists:

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root (next to `manage.py`):

```dotenv
SECRET_KEY=your-secret-key
DEBUG=True

EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-email@gmail.com
EMAIL_HOST_PASSWORD=your-16-character-app-password
```

Notes:

- No spaces around `=`.
- For Gmail, use a 16-character **App Password** (without spaces), not your normal password. 2-Step Verification must be enabled.
- For local testing without real emails, set this in `settings.py` and OTPs will print in the terminal:

  ```python
  EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
  ```

### 5. Run migrations

```bash
python manage.py makemigrations
python manage.py migrate
```

### 6. Create a superuser (optional)

```bash
python manage.py createsuperuser
```

### 7. Start the server

```bash
python manage.py runserver
```

The API is now available at `http://127.0.0.1:8000/`.

## API Documentation

| Documentation | URL |
|---|---|
| Swagger UI | `http://127.0.0.1:8000/swagger/` |
| ReDoc | `http://127.0.0.1:8000/redoc/` |
| OpenAPI schema | `http://127.0.0.1:8000/schema/` |

To test protected endpoints in Swagger, log in first, then click **Authorize** and enter `Bearer <access_token>`.

## Main Endpoints

| Method | Endpoint | Description | Auth |
|---|---|---|---|
| POST | `/register/` | Register a new user (sends OTP by email) | No |
| POST | `/verify-otp/` | Verify email with OTP | No |
| POST | `/login/` | Login and get access/refresh tokens | No |
| POST | `/token/refresh/` | Get a new access token | No |
| POST | `/logout/` | Logout (blacklists refresh token) | Yes |
| GET/PUT/PATCH | `/profile/` | View or update own profile | Yes |
| GET/POST | `/categories/` | List or create categories | Varies |
| GET/POST | `/products/` | List or create products | Varies |

See Swagger UI for the complete and up-to-date list.

## Authentication Flow

1. `POST /register/` with name, email, user_name, phone, password and role.
2. Check your email (or the terminal when using the console backend) for the 6-digit OTP.
3. `POST /verify-otp/` with:

   ```json
   {
       "email": "user@example.com",
       "otp": "123456"
   }
   ```

4. `POST /login/` to receive `access` and `refresh` tokens.
5. Send the access token in the header of protected requests:

   ```
   Authorization: Bearer <access_token>
   ```

## Rate Limiting

| Scope | Limit |
|---|---|
| Anonymous users | 20 / minute |
| Authenticated users | 60 / minute |
| Login | 5 / minute |
| Register | 5 / minute |
| OTP verification | 5 / minute |
| Token refresh | 10 / minute |

Exceeding a limit returns `429 Too Many Requests`.

## Security Notes

- Never commit `.env` or `db.sqlite3`. Both are listed in `.gitignore`.
- Rotate any secret (App Password, `SECRET_KEY`) that has been exposed publicly.
- Set `DEBUG=False` and configure `ALLOWED_HOSTS` in production.
- Use a shared cache such as Redis in production so rate limiting works across workers.

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/my-feature`)
3. Commit your changes (`git commit -m "Add my feature"`)
4. Push to the branch (`git push origin feature/my-feature`)
5. Open a Pull Request

## License

This project is for educational purposes (Bdcalling Academy project). Add a license of your choice if you plan to distribute it.
