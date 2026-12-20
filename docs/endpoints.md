---
comment: BeeStrike HTTP endpoint (JSON API + HTML Frontend) sözleşmesi.
updated: 20.12.2026
checklist: []
changelog: ["20.12.2026: Tüm 5 modül için /api/* JSON API ve prefix'siz temiz HTML frontend URL sözleşmesi oluşturuldu."]
---
# Endpoint Sözleşmesi (JSON API & HTML Frontend)

Bu doküman, BeeStrike uygulamasının **Uygulama (HTTP / Flask)** katmanı için ekip genelinde geçerli **hedef endpoint sözleşmesidir**.

- **Sistem iş kuralları** bu dokümanda tekrarlanmaz; tek kaynak her modülün kendi dokümanıdır:
  [Users](users.md) · [Teams](teams.md) · [Tournaments](tournaments.md) · [Matches](matches.md) · [Stats](stats.md)
- **Kod mimarisi ve katman ayrımı** için bkz. [Kod Mimarisi](architecture.md).

---

## 1. Genel URL ve Katman Kuralları

### 1.1. İki Yüzey Ayrımı (`/api/...` vs Temiz Frontend)

| Yüzey | URL Öneki | Dosya | Kullanım Amacı |
| :--- | :--- | :--- | :--- |
| **HTML Frontend** | `/`, `/teams`, `/tournaments`, `/matches`, `/stats` | `app/blueprints/<modül>/views.py` | Tarayıcı kullanıcı arayüzü (Jinja2 + Tailwind CSS). `GET` sayfalar HTML render eder; `POST` form aksiyonları **Post/Redirect/Get** (`flash` + `redirect`) uygular. |
| **JSON API** | `/api/...` | `app/blueprints/<modül>/api.py` *(veya `routes.py`)* | Otomatik HTTP/RBAC testleri (`tests/blueprints/`) ve programatik/AJAX erişim. Tüm girdi ve çıktılar JSON'dur. |

- İki yüzey de hiçbir iş kuralı veya SQL barındırmaz; aynı Flask'sız `app/system/<modül>/` fonksiyonlarını çağırır.
- HTML sayfalarında `/ui/...` veya `/view` gibi ek önekler kullanılmaz; temiz kaynak yolları doğrudan frontend'e aittir.

### 1.2. Kimlik Doğrulama, RBAC ve Hata Yanıtları

- **Oturum Taşıma:** `Authorization: Bearer <token>` başlığı veya `beestrike_session` (`HttpOnly`, `SameSite=Lax`) çerezi.
- **Aktör Kimliği Kuralı:** `user_id`, `organizer_id`, `captain_id`, `changed_by`, `decided_by`, `entered_by`, `reported_by` gibi işlem yapan aktör kimlikleri **asla** istek gövdesinden (JSON veya form) güvenilerek alınmaz; her zaman aktif oturumdan (`get_current_user()`) alınır.
- **Domain Hataları → HTTP Eşlemesi:**
  - **JSON API (`/api/*`):** `{"error": "<mesaj>"}` gövdesiyle:
    - `ValidationError` → `400`
    - `AuthenticationError` / oturum yok → `401`
    - `AuthorizationError` / rol veya sahiplik yok → `403`
    - `NotFoundError` → `404`
    - `ConflictError` / `BusinessRuleError` → `409`
  - **HTML Frontend (`views.py`):**
    - Oturumsuz korumalı erişim → `/login?next=<path>` yönlendirmesi (veya `401` `error.html`)
    - Yetkisiz erişim / bulunamayan kaynak → `error.html` (`status_code`, `error_title`, `error_message` bağlam değişkenleriyle `403` / `404`)
    - Form doğrulama veya iş kuralı hatası → `flash(str(exc), "error")` + ilgili sayfaya `redirect`

### 1.3. Yetki Kısaltmaları

| Kısaltma | Anlamı |
| :--- | :--- |
| `Public` | Misafir dahil herkes erişebilir. |
| `Guest` | Yalnızca oturum açmamış ziyaretçiler (oturumu açık kullanıcıya `403` / yönlendirme). |
| `Login` | Geçerli aktif oturumu bulunan herhangi bir kullanıcı. |
| `Captain` | İlgili aktif takımın kaptanı (oturumdan doğrulanır). |
| `Organizer` | Aktif `'organizer'` rolüne sahip kullanıcı. |
| `Organizer*` | Yalnızca ilgili turnuvanın **atanmış** organizatörü. |
| `Admin` | Aktif `'admin'` rolüne sahip kullanıcı. |

---

## 2. Users Modülü (Ömer Furkan Yürük)

Kaynak spesifikasyon: [docs/users.md](users.md)

### JSON API (`/api`)

| Method | Path | İlgili FR | Yetki | Temel Girdi / Sorgu | Başarı |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `POST` | `/api/auth/register` | FR-006 | `Guest` | `{ username, email, password }` | `201` |
| `POST` | `/api/auth/login` | FR-007 | `Guest` | `{ username, password }` *(kullanıcı adı veya e-posta; cookie + token döner)* | `200` |
| `POST` | `/api/auth/logout` | FR-008 | `Login` | *(çerez silinir)* | `200` |
| `GET` | `/api/auth/me` | FR-001 | `Login` | — | `200` |
| `GET` | `/api/profile` | FR-010 | `Login` | — | `200` |
| `PUT` | `/api/profile` | FR-010 | `Login` | `{ gamertag, country_code?, birth_date?, bio? }` | `200` |
| `GET` | `/api/players/<int:user_id>/profile` | FR-001 | `Public` | — | `200` |
| `PATCH` | `/api/me/password` | FR-009 | `Login` | `{ current_password, new_password }` *(tüm oturumlar kapanır)* | `200` |
| `GET` | `/api/me/sessions` | FR-005 | `Login` | — | `200` |
| `DELETE` | `/api/me/sessions/<int:session_id>` | FR-005 | `Login` | — | `200` |
| `GET` | `/api/me/activity` | FR-011 | `Login` | — | `200` |
| `GET` | `/api/admin/users` | FR-014 | `Admin` | `?search=&is_active=` | `200` |
| `GET` | `/api/admin/users/blocked` | FR-014 | `Admin` | — | `200` |
| `POST` | `/api/admin/users/<int:user_id>/activate` | FR-016 | `Admin` | — | `200` |
| `POST` | `/api/admin/users/<int:user_id>/deactivate` | FR-015 | `Admin` | — | `200` |
| `POST` | `/api/admin/users/<int:user_id>/roles` | FR-012 | `Admin` | `{ role }` | `201` |
| `DELETE` | `/api/admin/users/<int:user_id>/roles/<role_name>` | FR-013 | `Admin` | — | `200` |
| `PATCH` | `/api/admin/tournaments/<int:tournament_id>/organizer` | FR-017 | `Admin` | `{ organizer_id }` | `200` |

### HTML Frontend (`/`)

| Method | Path | İlgili FR | Yetki | Amaç |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/` | FR-001 | `Public` | Ana sayfa (`index.html`) |
| `GET` / `POST` | `/register` | FR-006 | `Guest` | Kayıt sayfası ve form işlemi |
| `GET` / `POST` | `/login` | FR-007 | `Guest` | Giriş sayfası ve form işlemi (`beestrike_session` çerezi) |
| `POST` | `/logout` | FR-008 | `Login` | Oturumdan çıkış |
| `GET` / `POST` | `/profile` | FR-010 | `Login` | Kendi oyuncu profilini görüntüleme / düzenleme |
| `GET` | `/players/<int:user_id>` | FR-001 | `Public` | Herkese açık oyuncu profili |
| `POST` | `/me/password` | FR-009 | `Login` | Şifre değiştirme formu |
| `GET` | `/me/sessions` | FR-005 | `Login` | Aktif oturumlar listesi |
| `POST` | `/me/sessions/<int:session_id>/close` | FR-005 | `Login` | Seçili aktif oturumu kapatma |
| `GET` | `/me/activity` | FR-011 | `Login` | Kişisel aktivite akışı |
| `GET` | `/admin/users` | FR-014 | `Admin` | Kullanıcı yönetimi, arama ve engelli organizatörler paneli |
| `POST` | `/admin/users/<int:user_id>/activate` | FR-016 | `Admin` | Hesabı yeniden aktifleştirme |
| `POST` | `/admin/users/<int:user_id>/deactivate` | FR-015 | `Admin` | Hesabı devre dışı bırakma |
| `POST` | `/admin/users/<int:user_id>/roles/grant` | FR-012 | `Admin` | Rol verme |
| `POST` | `/admin/users/<int:user_id>/roles/<role_name>/revoke` | FR-013 | `Admin` | Rol geri alma |
| `POST` | `/admin/tournaments/<int:tournament_id>/organizer` | FR-017 | `Admin` | Turnuva organizatörü devri |

---

## 3. Teams & Games Modülü (Doğukan Duran)

Kaynak spesifikasyon: [docs/teams.md](teams.md)

### JSON API (`/api/teams`)

| Method | Path | İlgili FR | Yetki | Temel Girdi / Sorgu | Başarı |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `GET` | `/api/teams/games` | FR-001 | `Public` | — | `200` |
| `POST` | `/api/teams/games` | FR-002 | `Admin` | `{ name, genre?, team_size }` | `201` |
| `PUT` | `/api/teams/games/<int:game_id>` | FR-003 | `Admin` | `{ name, genre?, team_size }` | `200` |
| `DELETE` | `/api/teams/games/<int:game_id>` | FR-004 | `Admin` | — | `200` |
| `GET` | `/api/teams` | FR-006 | `Public` | `?q=&game_id=&status=` | `200` |
| `POST` | `/api/teams` | FR-005 | `Login` | `{ game_id, name, tag }` | `201` |
| `GET` | `/api/teams/<int:team_id>` | FR-007 | `Public` | — *(takım detayı + aktif/geçmiş kadro)* | `200` |
| `POST` | `/api/teams/<int:team_id>/join-requests` | FR-011 | `Login` | `{ message? }` | `201` |
| `GET` | `/api/teams/<int:team_id>/join-requests` | FR-012 | `Captain` | — *(bekleyen istekler + `can_accept`)* | `200` |
| `POST` | `/api/teams/join-requests/<int:request_id>/decide` | FR-013 | `Captain` | `{ decision: "accepted" \| "rejected" }` | `200` |
| `POST` | `/api/teams/<int:team_id>/members/<int:user_id>/remove` | FR-008 | `Captain` | — | `200` |
| `PATCH` | `/api/teams/<int:team_id>/captain` | FR-009 | `Captain` | `{ captain_id }` | `200` |
| `POST` | `/api/teams/<int:team_id>/disband` | FR-010 | `Captain` | — | `200` |

### HTML Frontend (`/teams`)

| Method | Path | İlgili FR | Yetki | Amaç |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/teams/games` | FR-001 | `Public` | Oyun kataloğu (admin için ekleme/düzenleme/silme formları) |
| `POST` | `/teams/games/create` | FR-002 | `Admin` | Yeni oyun ekleme formu |
| `POST` | `/teams/games/<int:game_id>/update` | FR-003 | `Admin` | Oyun güncelleme formu |
| `POST` | `/teams/games/<int:game_id>/delete` | FR-004 | `Admin` | Oyun silme aksiyonu |
| `GET` | `/teams` | FR-006 | `Public` | Takım arama/filtreleme listesi (`?q=&game_id=&status=`) + kurma formu |
| `POST` | `/teams/create` | FR-005 | `Login` | Yeni takım kurma formu |
| `GET` | `/teams/<int:team_id>` | FR-007, FR-012 | `Public` | Takım detayı, kadro geçmişi, katılım isteği ve kaptan yönetim paneli |
| `POST` | `/teams/<int:team_id>/join` | FR-011 | `Login` | Katılım isteği gönderme formu |
| `POST` | `/teams/<int:team_id>/join-requests/<int:request_id>/decide` | FR-013 | `Captain` | Katılım isteği kabul/ret |
| `POST` | `/teams/<int:team_id>/members/<int:user_id>/remove` | FR-008 | `Captain` | Kadrodan üye çıkarma |
| `POST` | `/teams/<int:team_id>/captain/<int:new_captain_id>` | FR-009 | `Captain` | Kaptanlık devri |
| `POST` | `/teams/<int:team_id>/disband` | FR-010 | `Captain` | Takımı dağıtma |

---

## 4. Tournaments & Registrations Modülü (Mehmet Raşit Arda)

Kaynak spesifikasyon: [docs/tournaments.md](tournaments.md)

> **Not:** `Devam Ediyor → Tamamlandı` geçişi derece ve ödül kaydıyla birlikte atomik yürütüldüğü için yalnızca **Stats** modülündeki `finish` ucu üzerinden yapılır ([docs/stats.md](stats.md) `FR-001`).

### JSON API (`/api/tournaments`)

| Method | Path | İlgili FR | Yetki | Temel Girdi / Sorgu | Başarı |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `GET` | `/api/tournaments` | FR-001 | `Public` | `?game_id=&status=&start_date=&end_date=` | `200` |
| `GET` | `/api/tournaments/<int:tournament_id>` | FR-001 | `Public` | — | `200` |
| `POST` | `/api/tournaments` | FR-002 | `Organizer` | `{ game_id, name, description?, start_date, end_date, max_teams, prize_pool? }` | `201` |
| `PUT` | `/api/tournaments/<int:tournament_id>` | FR-003 | `Organizer*` | `{ game_id, name, description?, start_date, end_date, max_teams, prize_pool? }` *(yalnızca `draft`)* | `200` |
| `POST` | `/api/tournaments/<int:tournament_id>/open` | FR-004 | `Organizer*` | `{ note? }` (`draft → registration_open`) | `200` |
| `POST` | `/api/tournaments/<int:tournament_id>/close` | FR-004 | `Organizer*` | `{ note? }` (`registration_open → registration_closed`, bekleyen kayıt yok şartı) | `200` |
| `POST` | `/api/tournaments/<int:tournament_id>/start` | FR-004 | `Organizer*` | `{ note? }` (`registration_closed → ongoing`, ≥2 onaylı takım + güncel fikstür şartı) | `200` |
| `POST` | `/api/tournaments/<int:tournament_id>/cancel` | FR-005 | `Organizer*` | `{ note? }` (`finished` hariç iptal) | `200` |
| `GET` | `/api/tournaments/eligible` | FR-011 | `Captain` | `?team_id=<int>` *(takımın kayıt olabileceği açık turnuvalar)* | `200` |
| `GET` | `/api/tournaments/<int:tournament_id>/registrations` | FR-010 | `Organizer*` | — *(kayıt listesi + durum sayıları + kalan kontenjan)* | `200` |
| `POST` | `/api/tournaments/<int:tournament_id>/registrations` | FR-006 | `Captain` | `{ team_id }` | `201` |
| `POST` | `/api/tournaments/registrations/<int:registration_id>/withdraw` | FR-007 | `Captain` | — *(yalnızca `pending`)* | `200` |
| `POST` | `/api/tournaments/registrations/<int:registration_id>/approve` | FR-008 | `Organizer*` | — *(atomik + TOCTOU korumalı)* | `200` |
| `POST` | `/api/tournaments/registrations/<int:registration_id>/reject` | FR-008 | `Organizer*` | — *(yalnızca `pending` + `registration_open`)* | `200` |
| `PATCH` | `/api/tournaments/registrations/<int:registration_id>/seed` | FR-009 | `Organizer*` | `{ seed: int \| null }` (`1..max_teams` veya kaldırma) | `200` |

### HTML Frontend (`/tournaments`)

| Method | Path | İlgili FR | Yetki | Amaç |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/tournaments` | FR-001 | `Public` | Turnuva arama/filtreleme listesi + organizatör oluşturma formu |
| `POST` | `/tournaments/create` | FR-002 | `Organizer` | Yeni turnuva oluşturma formu |
| `GET` | `/tournaments/<int:tournament_id>` | FR-001, FR-010 | `Public` | Turnuva detayı, kaptan kayıt formu, organizatör durum/kayıt/seed yönetimi |
| `POST` | `/tournaments/<int:tournament_id>/edit` | FR-003 | `Organizer*` | Taslak turnuva düzenleme formu |
| `POST` | `/tournaments/<int:tournament_id>/open` | FR-004 | `Organizer*` | Kayıtları açma |
| `POST` | `/tournaments/<int:tournament_id>/close` | FR-004 | `Organizer*` | Kayıtları kapatma |
| `POST` | `/tournaments/<int:tournament_id>/start` | FR-004 | `Organizer*` | Turnuvayı başlatma |
| `POST` | `/tournaments/<int:tournament_id>/cancel` | FR-005 | `Organizer*` | Turnuvayı iptal etme |
| `GET` | `/tournaments/eligible` | FR-011 | `Captain` | Takım için uygun açık turnuvalar (`?team_id=<int>`) |
| `POST` | `/tournaments/<int:tournament_id>/register` | FR-006 | `Captain` | Takım kayıt başvurusu |
| `POST` | `/tournaments/registrations/<int:registration_id>/withdraw` | FR-007 | `Captain` | Bekleyen kaydı geri çekme |
| `POST` | `/tournaments/registrations/<int:registration_id>/approve` | FR-008 | `Organizer*` | Kayıt onaylama |
| `POST` | `/tournaments/registrations/<int:registration_id>/reject` | FR-008 | `Organizer*` | Kayıt reddetme |
| `POST` | `/tournaments/registrations/<int:registration_id>/seed` | FR-009 | `Organizer*` | Seri başı atama / güncelleme |

---

## 5. Matches & Brackets Modülü (Muhammet Ahmet Saydam)

Kaynak spesifikasyon: [docs/matches.md](matches.md)

> **Not:** Turnuva kimliği (`tournament_id`) ile maç kimliğinin (`match_id`) karışmaması için turnuva kapsamlı uçlar `/tournaments/<tournament_id>` altında, tekil maç uçları doğrudan `/<match_id>` altında tanımlanır.

### JSON API (`/api/matches`)

| Method | Path | İlgili FR | Yetki | Temel Girdi / Sorgu | Başarı |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `GET` | `/api/matches/tournaments/<int:tournament_id>` | FR-001 | `Public` | — *(tur/maç sırasıyla fikstür + `best_of`)* | `200` |
| `GET` | `/api/matches/upcoming` | FR-001 | `Public` | `?tournament_id=` *(yaklaşan maçlar)* | `200` |
| `GET` | `/api/matches/tournaments/<int:tournament_id>/path/<int:team_id>` | FR-001 | `Public` | — *(takımın final yolu; maç yoksa `404`)* | `200` |
| `POST` | `/api/matches/tournaments/<int:tournament_id>/generate` | FR-002 | `Organizer*` | `{ best_of?: 1 \| 3 \| 5 }` *(yalnızca `registration_closed`)* | `201` |
| `PATCH` | `/api/matches/<int:match_id>/schedule` | FR-003 | `Organizer*` | `{ scheduled_at }` *(ISO-8601)* | `200` |
| `PATCH` | `/api/matches/<int:match_id>/format` | FR-010 | `Organizer*` | `{ best_of: 1 \| 3 \| 5 }` *(tüm tura atomik uygulanır; tur kilidi)* | `200` |
| `PATCH` | `/api/matches/<int:match_id>/result` | FR-004, FR-005, FR-009 | `Organizer*` | `{ team1_score, team2_score, winner_team_id }` *(doğrudan giriş veya düzeltme)* | `200` |
| `POST` | `/api/matches/<int:match_id>/reports` | FR-006 | `Captain` | `{ reporting_team_id, team1_score, team2_score, winner_team_id }` | `201` |
| `GET` | `/api/matches/<int:match_id>/reports` | FR-007 | `Organizer*` | — *(maça ait sonuç raporları)* | `200` |
| `GET` | `/api/matches/needs-review` | FR-007 | `Organizer` | `?tournament_id=` *(yalnızca kendi turnuvalarındaki bekleyen/çelişkili raporlar)* | `200` |
| `POST` | `/api/matches/reports/<int:report_id>/confirm` | FR-008, FR-005 | `Organizer*` | — *(onayla, resmi sonuca yaz, ilerlet, diğerlerini kapat)* | `200` |
| `POST` | `/api/matches/reports/<int:report_id>/reject` | FR-008 | `Organizer*` | — *(raporu reddet)* | `200` |

### HTML Frontend (`/matches`)

| Method | Path | İlgili FR | Yetki | Amaç |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/matches/tournaments/<int:tournament_id>` | FR-001 | `Public` | Turnuva fikstürü (bracket); organizatör ve kaptan aksiyon formları |
| `GET` | `/matches/tournaments/<int:tournament_id>/path/<int:team_id>` | FR-001 | `Public` | Takımın fikstür yolu |
| `GET` | `/matches/upcoming` | FR-001 | `Public` | Yaklaşan maçlar listesi (`?tournament_id=`) |
| `GET` | `/matches/needs-review` | FR-007 | `Organizer` | Bekleyen ve çelişkili sonuç raporları inceleme kuyruğu |
| `POST` | `/matches/tournaments/<int:tournament_id>/generate` | FR-002 | `Organizer*` | Fikstür oluşturma / yeniden oluşturma |
| `POST` | `/matches/<int:match_id>/schedule` | FR-003 | `Organizer*` | Maç zamanı planlama |
| `POST` | `/matches/<int:match_id>/format` | FR-010 | `Organizer*` | Tur seri formatını (Bo1 / Bo3 / Bo5) değiştirme |
| `POST` | `/matches/<int:match_id>/result` | FR-004, FR-009 | `Organizer*` | Resmi maç sonucu girme / düzeltme |
| `POST` | `/matches/<int:match_id>/reports` | FR-006 | `Captain` | Kaptan sonuç raporu gönderme |
| `POST` | `/matches/reports/<int:report_id>/confirm` | FR-008 | `Organizer*` | Kaptan raporunu onaylama |
| `POST` | `/matches/reports/<int:report_id>/reject` | FR-008 | `Organizer*` | Kaptan raporunu reddetme |

---

## 6. Stats, Rankings & History Modülü (Emre Erbekin)

Kaynak spesifikasyon: [docs/stats.md](stats.md)

### JSON API (`/api/stats`)

| Method | Path | İlgili FR | Yetki | Temel Girdi / Sorgu | Başarı |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `POST` | `/api/stats/tournaments/<int:tournament_id>/finish` | FR-001 | `Organizer*` | `{ note? }` *(atomik tamamlama + derece/ödül dondurma)* | `200` |
| `GET` | `/api/stats/tournaments/history` | FR-002 | `Public` | `?game_id=&status=finished\|cancelled` | `200` |
| `GET` | `/api/stats/tournaments/<int:tournament_id>/placements` | FR-002 | `Public` | — | `200` |
| `GET` | `/api/stats/tournaments/<int:tournament_id>/history` | FR-002 | `Public` | — *(durum zaman çizelgesi)* | `200` |
| `GET` | `/api/stats/games/<int:game_id>/rankings` | FR-003 | `Public` | — | `200` |
| `GET` | `/api/stats/teams/<int:team_id>` | FR-004 | `Public` | — *(takım istatistikleri + derece geçmişi)* | `200` |
| `GET` | `/api/stats/players/<int:user_id>` | FR-005 | `Public` | — *(oyuncu kariyer istatistikleri + turnuva geçmişi)* | `200` |
| `GET` | `/api/stats/head-to-head` | FR-006 | `Public` | `?team1_id=<int>&team2_id=<int>` | `200` |
| `GET` | `/api/stats/dashboard` | FR-007 | `Admin` / `Organizer` | — | `200` |

### HTML Frontend (`/stats`)

| Method | Path | İlgili FR | Yetki | Amaç |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/stats/rankings` | FR-003 | `Public` | Oyun bazında takım sıralaması (`?game_id=`) |
| `GET` | `/stats/history` | FR-002 | `Public` | Geçmiş turnuvalar listesi (`?game_id=&status=`) |
| `GET` | `/stats/tournaments/<int:tournament_id>` | FR-001, FR-002 | `Public` | Turnuva dereceleri, ödüller, zaman çizelgesi (ve atanmış organizatör için bitirme formu) |
| `POST` | `/stats/tournaments/<int:tournament_id>/finish` | FR-001 | `Organizer*` | Turnuvayı tamamlama formu |
| `GET` | `/stats/teams/<int:team_id>` | FR-004 | `Public` | Takım istatistik sayfası |
| `GET` | `/stats/players` | FR-005 | `Public` | Oyuncu istatistikleri dizini |
| `GET` | `/stats/players/<int:user_id>` | FR-005 | `Public` | Oyuncu kariyer istatistikleri ve turnuva geçmişi |
| `GET` | `/stats/head-to-head` | FR-006 | `Public` | İki takım arası kafa kafaya karşılaştırma (`?team1_id=&team2_id=`) |
| `GET` | `/stats/dashboard` | FR-007 | `Admin` / `Organizer` | Yönetim ve organizatör kontrol paneli |

---

## 7. Doğrulama ve Geçiş Notu

- Kayıtlı tüm rotalar `flask --app run routes` komutuyla bu sözleşmeye karşı doğrulanabilir.
- Mevcut blueprintler bu sözleşmeye geçirilirken:
  1. JSON API blueprintleri `/api/...` önekine alınır (`users`, `teams`, `tournaments`, `matches`, `stats`).
  2. Mevcut `/stats/ui/*` ve `/teams/view*` HTML yolları prefix'siz temiz `/stats/*` ve `/teams/*` yollarına taşınır.
  3. `@login_required` ve `@role_required` dekoratörleri `/api/*` isteklerinde JSON, diğer isteklerde HTML hata/yönlendirme döndürecek şekilde ortaklaştırılır.
