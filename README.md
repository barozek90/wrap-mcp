# wrap-mcp

Launcher dla serwerów MCP. Odczytuje wpisy z **1Password**, **Bitwarden / Vaultwarden**,
**HashiCorp Vault** (także OpenBao) lub **KeePassXC**, przekazuje je serwerowi jako zmienne
środowiskowe i opcjonalnie generuje `clouds.yaml` + `secure.yaml` dla OpenStacka w prywatnym
katalogu w RAM. Na koniec **zastępuje się** właściwym serwerem MCP (`exec`): klient rozmawia z
serwerem bezpośrednio po stdio, a launcher nic nie wypisuje na stdout.

Dzięki temu nie trzeba eksportować haseł ani tokenów do środowiska, a w configu klienta zamiast
wartości wpisujesz referencje (`op://…`, `bw://…`, `vault://…`, `kp://…`).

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
`/bin` za PATH klienta), `XDG_RUNTIME_DIR` i adres DBus, a nieistniejącą ścieżkę bezwzględną do
polecenia serwera zastępuje tym, co znajdzie w PATH.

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

Zmienne `WRAP_MCP_*` i `KEEPASSXC_PASSWORD` są zawsze usuwane przed startem serwera.

## Test ręczny

```bash
wrap-mcp --check                                   # przygotuj wszystko, wypisz podsumowanie (bez sekretów)
wrap-mcp --check --debug                           # + diagnostyka (HOME, PATH, lokalizacja op/bw/vault/keepassxc-cli/uvx)
OS_CLOUD=example-cloud wrap-mcp --profile openstack --backend bw --check
GITLAB_TOKEN=op://Private/gitlab/token wrap-mcp -- env | grep GITLAB    # co zobaczy serwer
```

Bez instalacji: `uvx --from git+https://github.com/barozek90/wrap-mcp.git@<HASH> wrap-mcp --check`,
a z poziomu repo `uv run wrap-mcp --check`.

## Bezpieczeństwo

- Hasła z `secure.yaml` trafiają jako jawny tekst do plików `0600` w katalogu `0700` w RAM
  (`$XDG_RUNTIME_DIR`, potem `/run/user/<uid>`, potem `/dev/shm`; dopiero w ostateczności `/tmp`
  z ostrzeżeniem). Katalog musi należeć do Ciebie, nie być symlinkiem i nie być otwarty dla
  innych, inaczej launcher przerywa pracę. Zapis jest atomowy, a nazwa katalogu zależy od
  backendu, selektora i wybranej chmury, więc równoległe instancje się nie psują.
- Każde CLI jest wołane z timeoutem i z `stdin=/dev/null` (`bw` dodatkowo z `--nointeraction`),
  więc zablokowany sejf kończy się błędem zamiast czekać na hasło w strumieniu MCP. Hasło
  KeePassXC idzie do `keepassxc-cli` przez stdin, a nie przez argumenty ani środowisko.
- Komunikaty błędów zawierają etap i stderr CLI, nigdy wartości pól. `--check` wypisuje tylko
  referencje i nazwy zmiennych.
- KeePassXC: baza jest odblokowywana raz na uruchomienie (`keepassxc-cli export -f xml`), a
  odszyfrowany XML istnieje tylko w pamięci launchera, która znika po `exec`.
- `session_file` (Bitwarden) i `token_file` (HashiCorp) trafiają tylko do CLI, nie do serwera.
- Pinuj commit wrappera i serwera w configu klienta. Aktualizacja = podmiana hasha po przeglądzie zmian.

## Rozwój

```bash
uv sync
uv run pytest
```

Testy używają atrap `op`, `bw`, CLI HashiCorp (`hcv`) i `keepassxc-cli` generowanych w testach,
więc nie wymagają żadnego sejfu. W danych testowych używaj tylko placeholderów
(`EXAMPLE-CLOUD`, `*.example`). Nazwy plików w repo nie powinny zawierać słów `vault`/`secret`
(np. dlatego backend HashiCorp jest w `hashicorp.py`).
