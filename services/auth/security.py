""" OK
Auth güvenlik yardımcıları — şifre ve token/kod hash'leme.
(JWT üretimi burada DEĞİL; o shared/jwt_utils.py'da.)

İki farklı teknik, bilerek:
  - Şifre  -> bcrypt : yavaş + otomatik salt. Şifreler kısa/tahmin edilebilir
                       olduğu için hash YAVAŞ olmalı (brute-force zorlaşsın).
  - Token/kod -> SHA-256 : hızlı. Refresh token zaten uzun & rastgele (yüksek
                       entropi), bcrypt'e gerek yok; sadece DB'de düz durmasın diye.
"""

import hashlib
import secrets

import bcrypt


# ---- Şifre (bcrypt) --------------------------------------------------------

def hash_password(password: str) -> str:
    """Düz şifreyi bcrypt ile hash'ler. DB'ye bunun sonucu (credentials.password_hash) yazılır."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    """Giriş sırasında: kullanıcının girdiği şifre, kayıtlı hash ile uyuşuyor mu?"""
    return bcrypt.checkpw(password.encode(), password_hash.encode())


# ---- Token / doğrulama kodu (SHA-256) --------------------------------------

def hash_token(token: str) -> str:
    """Refresh token'ı veya e-posta doğrulama kodunu hash'ler.

    DB'de token'ın/kodun kendisi değil, bunun sonucu tutulur
    (refresh_tokens.token_hash, email_verifications.code_hash). Doğrularken
    geleni tekrar hash'leyip karşılaştırırız — düz metni hiç saklamayız.
    """
    return hashlib.sha256(token.encode()).hexdigest()


# ---- Aktivasyon kodu (secrets) ---------------------------------------------

def generate_activation_code() -> str:
    """6 haneli rastgele e-posta doğrulama kodu (kriptografik olarak güvenli).

    secrets kullanılır (random DEĞİL — random tahmin edilebilir, kod için uygun değil).
    str döner çünkü baştaki sıfırlar önemli: '004217' de geçerli bir koddur.
    Üretilen kod kullanıcıya e-postayla gider; DB'ye hash'i yazılır (bkz. hash_token).
    """
    # Her basamak için 0-9 arasından güvenli seçim yapıp birleştir (6 basamak).
    return "".join([secrets.choice("0123456789") for _ in range(6)])
