# wrap-mcp

Launcher dla serwerów MCP. Odczytuje wpisy z **1Password**, **Bitwarden / Vaultwarden**,
**HashiCorp Vault** (także OpenBao) lub **KeePassXC**, przekazuje je serwerowi jako zmienne
środowiskowe i opcjonalnie generuje `clouds.yaml` + `secure.yaml` dla OpenStacka w prywatnym
katalogu w RAM. Na koniec **zastępuje się** właściwym serwerem MCP (`exec`): klient rozmawia z
serwerem bezpośrednio po stdio, a launcher nic nie wypisuje na stdout.

Dzięki temu nie trzeba eksportować haseł ani tokenów do środowiska, a w configu klienta zamiast
wartości wpisujesz referencje (`op://…`, `bw://…`, `vault://…`, `kp://…`).

**Pierwszy raz? Zacznij od [QUICKSTART.md](QUICKSTART.md)**: instrukcja krok po kroku dla
KeePassXC, 1Password i Bitwardena, od instalacji po działający serwer.

Wymagania: Python >= 3.11 (tylko biblioteka standardowa, `uvx` nic nie dociąga) oraz CLI
używanego backendu:

| backend | CLI | odblokowanie |
|---------|-----|--------------|
| `1password` (`op`) | `op` | aplikacja z integracją CLI (Settings -> Developer -> *Integrate with 1Password CLI*) lub `OP_SERVICE_ACCOUNT_TOKEN` |
| `bitwarden` (`bw`, `vaultwarden`) | `bw` | `bw config server https://vw.example` (Vaultwarden), `bw login`, `bw unlock`; klucz sesji w `BW_SESSION` lub w pliku `session_file` |
| `hashicorp` (`vault`, `openbao`) | `vault` lub `bao` | `vault login` (token w `~/.vault-token`), `VAULT_ADDR` lub `address` w profilu |
| `keepassxc` (`kp`, `keepass`) | `keepassxc-cli` >= 2.6 | hasło z `password_command`, `password_ref`, `KEEPASSXC_PASSWORD` albo sam `key_file` |

## Użycie w kliencie MCP (uvx z gita)

Składnia: `wrap-mcp [opcje] -- POLECENIE [ARGUMENTY...]`. Pinuj **oba** repozytoria do
przejrzanych commitów: launcher widzi wszystkie sekrety, a `@main` oznaczałoby, że każdy z
prawem do pushu je odczyta.

### Tylko zmienne (referencje w `env`)

Każda zmienna, której wartość jest referencją, zostanie podmieniona na wartość z sejfu
(jak `op run`). Pozostałe przechodzą bez zmian.

```bash
claude mcp add --transport stdio --scope user \
  --env GITLAB_TOKEN=op://Private/gitlab/token \
  --env GRAFANA_TOKEN='bw://grafana#api_token' \
  gitlab -- \
  uvx --from git+https://github.com/barozek90/wrap-mcp.git@<HASH_WRAPPERA> \
  wrap-mcp -- \
  uvx --from git+https://github.com/example/mcp-gitlab.git@<HASH_SERWERA> mcp-gitlab
```

### OpenStack (`clouds.yaml` + `secure.yaml`)

```bash
claude mcp add --transport stdio --scope user \
  --env OS_CLOUD=example-cloud \
  openstack -- \
  uvx --from git+https://github.com/barozek90/wrap-mcp.git@<HASH_WRAPPERA> \
  wrap-mcp --profile openstack -- \
  uvx --from git+https://github.com/barozek90/mcp-openstack.git@<HASH_SERWERA> mcp-openstack
```

Inny backend dla wbudowanego profilu: `wrap-mcp --profile openstack --backend keepassxc -- …`
(albo zmienna `WRAP_MCP_BACKEND`).

Aplikacja desktopowa (`claude_desktop_config.json`, klucz `mcpServers`):

```json
"openstack": {
  "command": "uvx",
  "args": [
    "--from", "git+https://github.com/barozek90/wrap-mcp.git@<HASH_WRAPPERA>",
    "wrap-mcp", "--profile", "openstack", "--",
    "uvx", "--from", "git+https://github.com/barozek90/mcp-openstack.git@<HASH_SERWERA>",
    "mcp-openstack"
  ],
  "env": { "OS_CLOUD": "example-cloud" }
}
```

Jeśli `uvx` nie jest w PATH klienta GUI, podaj pełną ścieżkę (`type -a uvx`) jako `command`.
Launcher sam uzupełnia `HOME`, `PATH` (dopisuje `~/.local/bin`, `/usr/local/bin`, `/usr/bin`,
`/bin` za PATH klienta), `XDG_RUNTIME_DIR` i adres DBus. Polecenie serwera podane ze ścieżką
musi istnieć: launcher nie zgaduje i nie szuka programu o tej samej nazwie w PATH.

## Referencje

| składnia | backend |
|----------|---------|
| `op://SEJF/ITEM/POLE` | 1Password, przekazywana bez zmian do `op read` (pełna składnia `op`) |
| `bw://ITEM[#POLE]` | Bitwarden / Vaultwarden, ITEM = nazwa lub id |
| `vault://MOUNT/ŚCIEŻKA[#POLE]` | HashiCorp Vault / OpenBao, KV v1 i v2 |
| `kp://GRUPA/…/WPIS[#POLE]` | KeePassXC, ścieżka od grupy głównej (nazwa grupy głównej opcjonalna) |

`POLE` domyślnie `password`, porównywane bez rozróżniania wielkości liter. Pola standardowe:
`username`, `password`, `url` (Bitwarden: pierwszy URI, KeePassXC: `URL`), `notes`, plus pola
własne (Bitwarden *custom fields*, atrybuty KeePassXC, klucze w KV). W `vault://` bez `#POLE`
przy jednym kluczu w sekrecie zwracany jest ten klucz. Znaki `#` i `%` w nazwach koduj jako
`%23` i `%25`.

## Dostawca `openstack`

Wpis = jedna chmura. Tytuł wpisu (dla HashiCorp: nazwa klucza pod ścieżką) jest nazwą chmury,
przepisywaną 1:1 i dopasowywaną do `OS_CLOUD` bez rozróżniania wielkości liter.

| backend | które wpisy | domyślnie |
|---------|-------------|-----------|
| `1password` | `vault` + `tag` (zmienne `OP_VAULT`, `OP_TAG` mają pierwszeństwo) | `Private`, `OS_TAG` |
| `bitwarden` | `folder` | `OpenStack` |
| `hashicorp` | `path`, każdy klucz bezpośrednio pod nią | `secret/openstack` |
| `keepassxc` | `group` (bez podgrup) i/lub `tag` | `OpenStack` |

Pola (etykiety bez rozróżniania wielkości liter):

| pole | |
|------|--|
| `website` / `url` / `auth_url` | wymagane, adres Keystone (1Password: URL itemu ma pierwszeństwo) |
| `username`, `password` | wymagane |
| `region_name` | domyślnie tytuł wpisu |
| `user_domain_name` | domyślnie `Default` |
| `project_name`, `project_domain_name` | domyślnie `admin`, `Default` |
| `system_scope` = `all` | scope systemowy; wyklucza pola `project_*` |
| `interface` | domyślnie `public` |
| `identity_api_version` | domyślnie `3` (musi być liczbą) |
| `verify_cert` | `true` (domyślnie) / `false`; dozwolone `true/false`, `yes/no`, `1/0` |

`verify_cert = false` zapisuje `verify: false` w `clouds.yaml` i wypisuje ostrzeżenie w
podsumowaniu. Serwer dostaje `OS_CLIENT_CONFIG_FILE` i `OS_CLIENT_SECURE_FILE`, a przy
ustawionym `OS_CLOUD` dokładną nazwę z wpisu w `OS_CLOUD` i `CLOUD_NAME` (w pliku z hasłami
jest wtedy tylko ta jedna chmura).

Oba pliki są domyślnie zapieczętowanymi plikami w pamięci (`memfd`), przekazanymi serwerowi jako
`/proc/self/fd/N`: nic nie trafia do żadnego systemu plików i nic nie zostaje po zakończeniu
serwera. Jeśli serwer startuje przez pośrednika, który zamyka odziedziczone deskryptory (objaw:
„no such file” dla `/proc/self/fd/N`), ustaw w dostawcy `files = "tmpfs"`. Pliki `0600` trafiają
wtedy do prywatnego katalogu w `$XDG_RUNTIME_DIR` i **zostają tam do wylogowania**.

Przy braku pola lub błędnej wartości launcher kończy się z kodem 1 i komunikatem ze wskazaniem
etapu i parametru, np.
`wrap-mcp: BŁĄD [openstack/wpis 'EXAMPLE-CLOUD'] brakuje wymaganych pól: website, username`.

## Profile (TOML)

`~/.config/wrap-mcp/profiles/<nazwa>.toml` (`$XDG_CONFIG_HOME` jest respektowany), wybierany
przez `--profile <nazwa>`, `--profile-file <ścieżka>` lub `WRAP_MCP_PROFILE`. Profil zawiera
nazwy sejfów, folderów, ścieżek i referencje, **nigdy sekrety**. Pełny przykład:
[examples/profile.toml](examples/profile.toml).

```toml
backend = "keepassxc"

[backends.keepassxc]
database = "~/Passwords.kdbx"
password_command = ["secret-tool", "lookup", "keepassxc", "main"]

[[provider]]
type  = "openstack"
group = "OpenStack"

[[provider]]
type = "env"
[provider.vars]
GITLAB_TOKEN = "op://Private/gitlab/token"     # backendy można mieszać
JIRA_TOKEN   = "kp://Work/Jira#token"
```

Wbudowane profile: `default` (tylko referencje z `env`, używany bez `--profile`) i `openstack`
(jeden dostawca `openstack`). Plik o tej samej nazwie ma pierwszeństwo przed wbudowanym. Dwóch
dostawców nie może ustawiać tej samej zmiennej (błąd z jej nazwą).

Profil może uruchamiać polecenia (`password_command`), więc launcher odrzuca plik, który nie
należy do Ciebie (lub roota) albo który ktoś inny może zmienić: on sam lub jego katalog jest
zapisywalny dla wszystkich albo dla grupy innej niż Twoja prywatna. Naprawa: `chmod go-w`.

## Polityka: która referencja dla którego polecenia

Bez polityki launcher rozwiąże **każdą** referencję, jaką znajdzie w środowisku lub profilu.
Wystarczy więc, że ktoś wpłynie na środowisko serwera (`.envrc` w sklonowanym repo, skopiowany
config klienta), żeby poprosić o dowolny wpis z sejfu. Polityka to allowlista w
`~/.config/wrap-mcp/policy.toml`. Katalog domowy jest brany z bazy użytkowników, a nie z `$HOME`
czy `$XDG_CONFIG_HOME`, więc środowisko nie może wskazać innego pliku. Obowiązują te same
wymagania co do właściciela i uprawnień, co dla profilu.

```toml
[[allow]]
refs     = ["op://Private/gitlab", "kp://Work/*"]
commands = ["~/.local/bin/uvx"]                                              # opcjonalnie
argv     = ["* --from git+https://github.com/example/mcp-gitlab.git@* mcp-gitlab"]   # opcjonalnie

[[allow]]
refs = ["bw://grafana#api_token"]
```

- `refs`: wzorce w stylu powłoki (`*` obejmuje też `/`). Wzorzec wskazujący wpis
  (`kp://Work/Jira`, `op://Private/gitlab`) obejmuje wszystkie jego pola, a wzorzec z polem
  (`bw://grafana#api_token`, `op://Private/gitlab/token`) tylko to jedno.
- `commands`: rozwiązana ścieżka polecenia serwera (po `realpath`). `argv`: cała linia poleceń
  połączona spacjami. Reguła bez nich dotyczy każdego polecenia.
- Dostawca `openstack` sprawdza każdy wczytywany wpis jako `op://SEJF/TYTUŁ`, `bw://TYTUŁ`,
  `vault://ŚCIEŻKA/KLUCZ` lub `kp://GRUPA/TYTUŁ`.
- `password_ref` z profilu (hasło główne KeePassXC) nie podlega polityce, bo nie trafia do
  serwera; nie trzeba go dopisywać i nikt nie dostanie go przez zmienną.
- Referencje z segmentem `..` są odrzucane.

Plik istnieje: referencja spoza listy kończy start błędem z nazwą zmiennej, zanim launcher
zawoła CLI sejfu. Pliku nie ma: wszystko jest dozwolone, a launcher wypisuje o tym uwagę na
stderr przy każdym wydaniu sekretu oraz w `--check`.

### Zmienne środowiskowe

| zmienna | znaczenie | domyślnie |
|---------|-----------|-----------|
| `WRAP_MCP_PROFILE` | nazwa profilu | `default` |
| `WRAP_MCP_BACKEND` | domyślny backend (jak `--backend`) | z profilu, potem `1password` |
| `WRAP_MCP_TIMEOUT` | sekundy na jedno wywołanie CLI | `timeout` z profilu, potem `60` |
| `WRAP_MCP_DEBUG` | `1` = diagnostyka na stderr | - |
| `OS_CLOUD` | generuj tylko tę chmurę | - |
| `OP_VAULT`, `OP_TAG` | selektor 1Password dla `openstack` | `Private`, `OS_TAG` |
| `KEEPASSXC_DATABASE` | baza KeePassXC, gdy brak `database` w profilu | - |
| `KEEPASSXC_PASSWORD` | hasło KeePassXC (może być referencją, np. `op://…`); nigdy nie trafia do serwera | - |

Zmienne `WRAP_MCP_*` są zawsze usuwane przed startem serwera. Usuwane są też poświadczenia
samych sejfów, żeby serwer dostał pojedyncze wartości, a nie klucz do całości:
`KEEPASSXC_PASSWORD`, `BW_SESSION`, `BW_PASSWORD`, `BW_CLIENTID`, `BW_CLIENTSECRET`,
`VAULT_TOKEN`, `BAO_TOKEN`, `OP_SERVICE_ACCOUNT_TOKEN`, `OP_CONNECT_TOKEN`, `OP_SESSION_*`.
CLI sejfu nadal je widzi. Jeśli serwer naprawdę potrzebuje którejś z nich, wymień ją w profilu:
`keep = ["VAULT_TOKEN"]`. Zmienna o takiej nazwie ustawiona przez referencję
(`VAULT_TOKEN=op://…`) trafia do serwera normalnie.

## Test ręczny

```bash
wrap-mcp --check                                   # przygotuj wszystko, wypisz podsumowanie (bez sekretów)
wrap-mcp --check --debug                           # + diagnostyka (HOME, PATH, lokalizacja op/bw/vault/keepassxc-cli/uvx)
OS_CLOUD=example-cloud wrap-mcp --profile openstack --backend bw --check
GITLAB_TOKEN=op://Private/gitlab/token wrap-mcp --check                 # które zmienne dostanie serwer
```

`--check` pokazuje też stan polityki i listę usuniętych poświadczeń sejfu. Nie sprawdzaj
wartości przez `wrap-mcp -- env`: sekret trafia wtedy na terminal i do historii przewijania.

Bez instalacji: `uvx --from git+https://github.com/barozek90/wrap-mcp.git@<HASH> wrap-mcp --check`,
a z poziomu repo `uv run wrap-mcp --check`.

## Bezpieczeństwo

### Model zagrożeń

Launcher chroni przed:

- sekretami zapisanymi w configach klienta, profilach, historii powłoki i na dysku;
- wyłudzeniem dowolnego wpisu przez podstawioną referencję w środowisku ([polityka](#polityka-która-referencja-dla-którego-polecenia));
- przekazaniem serwerowi klucza do całego sejfu (`BW_SESSION`, `VAULT_TOKEN`, …);
- podstawionym `op` / `bw` / `keepassxc-cli` / `password_command` wcześniej w PATH oraz profilem
  lub polityką, którą mógł zmienić ktoś inny;
- uruchomieniem innego programu niż wskazany, gdy ścieżka w configu jest błędna.

Launcher **nie** chroni przed:

- innym procesem tego samego użytkownika: może on odczytać `/proc/<pid>/environ` serwera albo
  sam zawołać `op` / `bw` przy odblokowanym sejfie. Dotyczy to także agenta z dostępem do
  powłoki; ogranicza go sandbox i reguły `deny` klienta, nie launcher;
- złośliwym *poleceniem* w configu klienta (np. w `.mcp.json` ze sklonowanego repo). Tu jedyną
  zaporą jest zatwierdzanie serwerów MCP w kliencie, więc czytaj polecenie przed akceptacją;
- samym serwerem MCP: dostaje sekret w środowisku i może z nim zrobić wszystko. Stąd pinowanie
  commitów i możliwie wąskie tokeny.

`password_command = ["secret-tool", …]` oznacza, że hasło główne KeePassXC leży w pęku kluczy
odblokowanym po zalogowaniu i dostanie je bez pytania każdy proces użytkownika. To wygoda
kosztem ochrony, jaką daje hasło główne; rozważ `key_file` na osobnym nośniku albo `password_ref`
do sejfu, który pyta o zgodę (aplikacja 1Password).

### Szczegóły

- Launcher szuka CLI sejfu i `password_command` tylko w bezwzględnych katalogach PATH, których
  (ani samego pliku) nie może zmienić nikt poza Tobą i rootem. Pominięte kandydatury są
  wymienione w komunikacie błędu. Pełna ścieżka w profilu (`cli = "/usr/bin/op"`) omija PATH.
- Dane OpenStacka są w zapieczętowanych plikach w pamięci, a w trybie `files = "tmpfs"` jako
  jawny tekst w plikach `0600` w katalogu `0700` w RAM
  (`$XDG_RUNTIME_DIR`, potem `/run/user/<uid>`, potem `/dev/shm`; dopiero w ostateczności `/tmp`
  z ostrzeżeniem). Katalog musi należeć do Ciebie, nie być symlinkiem i nie być otwarty dla
  innych, inaczej launcher przerywa pracę. Zapis jest atomowy, a nazwa katalogu zależy od
  backendu, selektora i wybranej chmury, więc równoległe instancje się nie psują.
- Każde CLI jest wołane z timeoutem i z `stdin=/dev/null` (`bw` dodatkowo z `--nointeraction`),
  więc zablokowany sejf kończy się błędem zamiast czekać na hasło w strumieniu MCP. Hasło
  KeePassXC idzie do `keepassxc-cli` przez stdin, a nie przez argumenty ani środowisko. Jawne
  hasło w `KEEPASSXC_PASSWORD` działa, ale launcher wypisuje ostrzeżenie.
- Komunikaty błędów zawierają etap i stderr CLI (do 500 znaków), nigdy wartości pól. `--check`
  wypisuje tylko referencje i nazwy zmiennych.
- KeePassXC: baza jest odblokowywana raz na uruchomienie (`keepassxc-cli export -f xml`), a
  odszyfrowany XML istnieje tylko w pamięci launchera, która znika po `exec`.
- `session_file` (Bitwarden) i `token_file` (HashiCorp) trafiają tylko do CLI, nie do serwera.
- Pinuj commit wrappera i serwera w configu klienta. Aktualizacja = podmiana hasha po przeglądzie zmian.

## Rozwój

```bash
uv sync
uv run pytest
```

Testy uruchamiające launcher jako proces są pomijane, gdy istnieje Twoja własna
`~/.config/wrap-mcp/policy.toml` (jej ścieżki celowo nie da się przestawić zmienną).
Testy używają atrap `op`, `bw`, CLI HashiCorp (`hcv`) i `keepassxc-cli` generowanych w testach,
więc nie wymagają żadnego sejfu. W danych testowych używaj tylko placeholderów
(`EXAMPLE-CLOUD`, `*.example`). Nazwy plików w repo nie powinny zawierać słów `vault`/`secret`
(np. dlatego backend HashiCorp jest w `hashicorp.py`).
