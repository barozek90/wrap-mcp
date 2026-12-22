# wrap-mcp krok po kroku

Instrukcja dla trzech sejfów: [KeePassXC](#keepassxc), [1Password](#1password) i
[Bitwarden / Vaultwarden](#bitwarden--vaultwarden). Wybierz swój i idź po kolei. Każdy krok to
jedno polecenie albo jeden plik. Pełny opis opcji jest w [README.md](README.md).

Jak to działa w jednym zdaniu: w konfiguracji programu wpisujesz zamiast hasła **adres wpisu w
sejfie** (np. `kp://Work/Jira#token`), a `wrap-mcp` tuż przed startem programu podmienia ten
adres na prawdziwą wartość.

## Krok 0: instalacja (wspólna dla wszystkich)

1. Zainstaluj `uv` (jeśli `uv --version` nic nie wypisuje):

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Zainstaluj `wrap-mcp` z katalogu repozytorium:

   ```bash
   uv tool install .
   ```

3. Sprawdź, że działa. Powinieneś zobaczyć kilka linii zaczynających się od `profil:`:

   ```bash
   wrap-mcp --check
   ```

   Jeśli powłoka mówi „command not found”, dopisz `~/.local/bin` do PATH (`uv tool update-shell`)
   i otwórz nowy terminal.

Po każdej zmianie kodu w repozytorium powtórz krok 2 z dopiskiem `--reinstall`.

---

## KeePassXC

Potrzebujesz: pliku bazy `.kdbx` i hasła głównego do niej.

### 1. Zainstaluj KeePassXC

```bash
sudo apt install keepassxc libsecret-tools
```

Sprawdź wersję (musi być 2.6 lub nowsza):

```bash
keepassxc-cli --version
```

> Wersja ze Snapa nazywa polecenie `keepassxc.cli`. Wtedy w kroku 4 dopisz do profilu linię
> `cli = "/snap/bin/keepassxc.cli"`.

### 2. Dodaj wpis w bazie

W aplikacji KeePassXC utwórz grupę `Work`, a w niej wpis o tytule `Jira`. Token wklej w pole
**Hasło**. Adres tego wpisu to `kp://Work/Jira`.

Jeśli wolisz trzymać token w osobnym polu: zakładka **Zaawansowane** → **Dodatkowe atrybuty** →
dodaj atrybut `token`. Adres to wtedy `kp://Work/Jira#token`.

Zapisz bazę (Ctrl+S). Launcher czyta plik z dysku, nie z otwartej aplikacji.

### 3. Powiedz launcherowi, skąd wziąć hasło główne

Najprościej: zapisz je raz w systemowym pęku kluczy. Polecenie zapyta o hasło i nic nie wypisze:

```bash
secret-tool store --label="KeePassXC" keepassxc main
```

> Uwaga: po zalogowaniu do systemu to hasło może odczytać każdy program uruchomiony na Twoim
> koncie. Bezpieczniejsze warianty (plik klucza, hasło z 1Password) są w README.

### 4. Utwórz profil

```bash
mkdir -p ~/.config/wrap-mcp/profiles
```

Utwórz plik `~/.config/wrap-mcp/profiles/kp.toml` z taką treścią (popraw ścieżkę do swojej bazy):

```toml
backend = "keepassxc"

[backends.keepassxc]
database = "~/Passwords.kdbx"
password_command = ["secret-tool", "lookup", "keepassxc", "main"]
```

Zabezpiecz plik:

```bash
chmod 600 ~/.config/wrap-mcp/profiles/kp.toml
```

### 5. Sprawdź

```bash
JIRA_TOKEN='kp://Work/Jira#token' wrap-mcp --profile kp --check
```

Dobrze jest, gdy widzisz linię `env-ref: JIRA_TOKEN <= kp://Work/Jira#token` i żadnego `BŁĄD`.
Wartość tokenu celowo nie jest pokazywana.

### 6. Podłącz serwer MCP w Claude Code

Wzór: `wrap-mcp --profile kp -- <zwykłe polecenie serwera>`.

```bash
claude mcp add --transport stdio --scope user --env JIRA_TOKEN='kp://Work/Jira#token' jira -- wrap-mcp --profile kp -- uvx mcp-jira
```

`mcp-jira` to przykład: wstaw polecenie swojego serwera i nazwę zmiennej, której on oczekuje.
Potem przejdź do [kroku ostatniego](#krok-ostatni-ogranicz-co-wolno-wydać-zalecane).

---

## 1Password

Potrzebujesz: aplikacji 1Password na tym komputerze i konta, na które jesteś w niej zalogowany.

### 1. Zainstaluj CLI `op`

Postępuj według oficjalnej instrukcji: <https://developer.1password.com/docs/cli/get-started/>
(sekcja Linux). Na końcu to polecenie ma wypisać numer wersji:

```bash
op --version
```

### 2. Połącz CLI z aplikacją

W aplikacji 1Password: **Settings → Developer → Integrate with 1Password CLI** (zaznacz).

Sprawdź. Aplikacja zapyta o zgodę, a potem zobaczysz listę sejfów:

```bash
op vault list
```

### 3. Dodaj wpis i skopiuj jego adres

W aplikacji utwórz w sejfie `Private` wpis `gitlab` z polem `token`. Kliknij strzałkę przy polu
→ **Copy Secret Reference**. Dostaniesz adres w postaci `op://Private/gitlab/token`.

### 4. Sprawdź

Profil nie jest potrzebny: 1Password to backend domyślny.

```bash
GITLAB_TOKEN='op://Private/gitlab/token' wrap-mcp --check
```

Dobrze jest, gdy widzisz `env-ref: GITLAB_TOKEN <= op://Private/gitlab/token` i żadnego `BŁĄD`.

### 5. Podłącz serwer MCP w Claude Code

```bash
claude mcp add --transport stdio --scope user --env GITLAB_TOKEN='op://Private/gitlab/token' gitlab -- wrap-mcp -- uvx mcp-gitlab
```

`mcp-gitlab` to przykład: wstaw polecenie swojego serwera.

Przy starcie serwera aplikacja 1Password musi być uruchomiona i odblokowana. Jeśli pojawi się
okno z prośbą o zgodę, masz na kliknięcie 60 sekund.

Potem przejdź do [kroku ostatniego](#krok-ostatni-ogranicz-co-wolno-wydać-zalecane).

---

## Bitwarden / Vaultwarden

Potrzebujesz: konta Bitwarden (albo adresu własnego serwera Vaultwarden) i hasła głównego.

### 1. Zainstaluj CLI `bw`

```bash
sudo snap install bw
```

Sprawdź:

```bash
bw --version
```

### 2. Zaloguj się

Tylko dla Vaultwarden, najpierw wskaż swój serwer:

```bash
bw config server https://vw.example
```

Logowanie (zapyta o e-mail i hasło główne):

```bash
bw login
```

### 3. Odblokuj sejf i zapisz klucz sesji do pliku

```bash
mkdir -p ~/.config/wrap-mcp/profiles
```

Polecenie zapyta o hasło główne, a klucz sesji zapisze do pliku czytelnego tylko dla Ciebie:

```bash
(umask 077; bw unlock --raw > ~/.config/wrap-mcp/bw-session)
```

**Ten krok powtarzasz** po każdym `bw lock`, `bw logout` i zwykle po restarcie komputera. Objaw,
że trzeba: błąd `Vault is locked` przy starcie serwera.

### 4. Dodaj wpis

W Bitwardenie utwórz wpis typu Login o nazwie `grafana`. Token wklej w pole **Hasło**: adres to
`bw://grafana`. Albo dodaj **pole niestandardowe** `api_token`: adres to `bw://grafana#api_token`.

Nazwa wpisu musi być jednoznaczna. Jeśli masz kilka podobnych, użyj identyfikatora wpisu zamiast
nazwy (`bw://<id>`); identyfikator widać w adresie strony wpisu w sejfie webowym.

### 5. Utwórz profil

Plik `~/.config/wrap-mcp/profiles/bw.toml`:

```toml
backend = "bitwarden"

[backends.bitwarden]
session_file = "~/.config/wrap-mcp/bw-session"
sync = true
```

```bash
chmod 600 ~/.config/wrap-mcp/profiles/bw.toml
```

`sync = true` pobiera świeże dane z serwera przed każdym odczytem, więc nowy wpis jest widoczny
od razu.

### 6. Sprawdź

```bash
GRAFANA_TOKEN='bw://grafana#api_token' wrap-mcp --profile bw --check
```

Dobrze jest, gdy widzisz `env-ref: GRAFANA_TOKEN <= bw://grafana#api_token` i żadnego `BŁĄD`.

### 7. Podłącz serwer MCP w Claude Code

```bash
claude mcp add --transport stdio --scope user --env GRAFANA_TOKEN='bw://grafana#api_token' grafana -- wrap-mcp --profile bw -- uvx mcp-grafana
```

`mcp-grafana` to przykład: wstaw polecenie swojego serwera.

---

## Krok ostatni: ogranicz, co wolno wydać (zalecane)

Bez tego pliku launcher wyda **dowolny** wpis z sejfu każdemu programowi, który o niego poprosi,
i przypomina o tym napisem `polityka: BRAK`. Utwórz `~/.config/wrap-mcp/policy.toml` i wypisz w
nim tylko te adresy, których naprawdę używasz:

```toml
[[allow]]
refs = ["kp://Work/Jira", "op://Private/gitlab", "bw://grafana#api_token"]
```

```bash
chmod 600 ~/.config/wrap-mcp/policy.toml
```

Sprawdź ponownie poleceniem `--check` ze swojego sejfu. Zamiast `polityka: BRAK` ma być
`polityka: /home/…/policy.toml (reguły: 1)`. Każdy nowy adres trzeba od teraz dopisać do tej listy.

## Dowolny program, nie tylko MCP

Ten sam mechanizm działa w terminalu. Wszystko po `--` to zwykłe polecenie:

```bash
GITLAB_TOKEN='op://Private/gitlab/token' wrap-mcp -- glab issue list
```

Jeśli nie chcesz za każdym razem pisać zmiennych, wpisz je raz do profilu:

```toml
[[provider]]
type = "env"

[provider.vars]
GITLAB_TOKEN = "op://Private/gitlab/token"
JIRA_TOKEN   = "kp://Work/Jira#token"
```

## Gdy coś nie działa

Zacznij od tego polecenia: pokazuje, gdzie launcher szuka programów i co widzi w środowisku.

```bash
wrap-mcp --check --debug
```

| komunikat | co zrobić |
|-----------|-----------|
| `polecenie 'bw' … nie jest w zaufanym katalogu PATH` | CLI sejfu nie jest zainstalowane albo leży w katalogu, który może zmienić ktoś inny. Wpisz pełną ścieżkę w profilu: `cli = "/snap/bin/bw"` w sekcji `[backends.bitwarden]` |
| `… jest zapisywalny dla wszystkich` / `dla grupy` | `chmod go-w` na wskazanym pliku i jego katalogu |
| `nie jest dozwolona … przez politykę` | dopisz adres do `refs` w `policy.toml` |
| `Vault is locked` (Bitwarden) | powtórz krok 3 dla Bitwardena |
| `nie odpowiedziało w 60s` (1Password) | odblokuj aplikację 1Password i zaakceptuj okno zgody |
| `brak hasła do bazy KeePassXC` | brakuje `password_command` w profilu albo nie podałeś `--profile kp` |
| `Invalid credentials` (KeePassXC) | w pęku kluczy jest złe hasło: powtórz krok 3 dla KeePassXC |
| `brak wpisu 'Work/Jira'` | literówka w adresie albo baza nie została zapisana; wielkość liter w grupie i tytule ma znaczenie |
| `nie ma pola 'token' (dostępne pola: …)` | użyj jednej z nazw wymienionych w nawiasie |
| serwer MCP nie startuje, a w terminalu `--check` działa | klient nie widzi `wrap-mcp` w swoim PATH: w `claude mcp add` wpisz pełną ścieżkę z `which wrap-mcp` |
