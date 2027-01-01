# Установка CLI и Library API

[English](INSTALLATION.md) | [Русский](INSTALLATION.ru.md)

Translation of: INSTALLATION.md  
Reviewed against commit: f23e8c299790dff4006cdfdfa50583e788b454a7
Translation status: current

Поддерживаются Python 3.11 и 3.12 на Linux и Windows. Проверьте версию
выбранного интерпретатора; `requires-python >=3.11` не расширяет tested matrix.
Команды ниже рассчитаны на установку
[Allonym 0.8.1 Beta с PyPI](https://pypi.org/project/allonym/0.8.1/)
после публикации. Сверьте исходники по
[тегу `v0.8.1`](https://github.com/MRDK80/allonym/releases/tag/v0.8.1).
Если у вас установлена версия 0.8.0, сначала прочитайте
[инструкцию по обновлению](#candidate-upgrade).

Для CLI выберите pipx: его отдельное окружение не делает Library API доступным
вашему Python-проекту. Для Library API используйте отдельный venv с pip.
Установка требует доступа к PyPI; не отключайте TLS и не
используйте sudo. Диагностика doctor не отправляет внешних сетевых запросов.
Для подписанных операций настройте профиль и ключи по [примеру первого запуска](#первый-запуск-после-установки).

<!-- pgw-section: cli-install -->
## CLI через pipx

Bootstrap venv содержит только установщик pipx; приложение устанавливается в
собственное pipx-окружение. Глобальный Python и shell profile не меняются.
В примерах путь к `allonym` вычисляется через pipx, поэтому перезапуск shell и
`ensurepath` не требуются. Если pipx уже установлен, можно использовать его
вместо bootstrap venv. См. [официальную инструкцию pipx](https://pipx.pypa.io/stable/how-to/install-pipx.html).

### Linux (bash)

Откройте пустую рабочую папку. `ALLONYM_PYTHON` позволяет выбрать установленный
Python 3.11 вместо используемого по умолчанию 3.12.

<!-- pgw-install-smoke: cli-linux -->
```bash
set -e
Python="${ALLONYM_PYTHON:-python3.12}"
Source="allonym==0.8.1"
"$Python" -m venv .pipx-tools
PipxPython="$PWD/.pipx-tools/bin/python"
"$PipxPython" -m pip install pipx
"$PipxPython" -m pipx install --python "$Python" --index-url https://pypi.org/simple "$Source"
PipxBin="$("$PipxPython" -m pipx environment --value PIPX_BIN_DIR)"
Allonym="$PipxBin/allonym"
Pgw="$PipxBin/pgw"
"$PipxPython" -m pipx list --short
"$Allonym" --help
"$Allonym" --describe
"$Pgw" --describe
"$Allonym" doctor
```

### Windows PowerShell

Выберите установленный Python 3.11/3.12 командой `python --version` или задайте
`$env:ALLONYM_PYTHON` его путём. Активация и изменение ExecutionPolicy не нужны.

<!-- pgw-install-smoke: cli-windows -->
```powershell
$ErrorActionPreference = 'Stop'
$Python = if ($env:ALLONYM_PYTHON) { $env:ALLONYM_PYTHON } else { 'python' }
$Source = 'allonym==0.8.1'
& $Python -m venv .pipx-tools
if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
$PipxPython = Join-Path $PWD '.pipx-tools\Scripts\python.exe'
& $PipxPython -m pip install pipx
if ($LASTEXITCODE -ne 0) { throw 'pipx bootstrap failed' }
& $PipxPython -m pipx install --python $Python --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pipx install failed' }
$PipxBin = & $PipxPython -m pipx environment --value PIPX_BIN_DIR
if ($LASTEXITCODE -ne 0) { throw 'pipx path failed' }
$Allonym = Join-Path $PipxBin 'allonym.exe'
$Pgw = Join-Path $PipxBin 'pgw.exe'
& $PipxPython -m pipx list --short
if ($LASTEXITCODE -ne 0) { throw 'pipx list failed' }
& $Allonym --help
if ($LASTEXITCODE -ne 0) { throw 'help failed' }
& $Allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe failed' }
& $Pgw --describe
if ($LASTEXITCODE -ne 0) { throw 'compatibility describe failed' }
& $Allonym doctor
if ($LASTEXITCODE -ne 0) { throw 'doctor failed' }
```

<!-- pgw-section: library-install -->
## Library API через venv и pip

Откройте отдельную пустую папку для проекта. Версия печатается через
metadata: ни у `allonym`, ни у `pgw` нет отдельного флага `--version`.

### Linux (bash)

<!-- pgw-install-smoke: library-linux -->
```bash
set -e
Python="${ALLONYM_PYTHON:-python3.12}"
Source="allonym==0.8.1"
"$Python" -m venv .venv
VenvPython="$PWD/.venv/bin/python"
"$VenvPython" -m pip install --index-url https://pypi.org/simple "$Source"
"$VenvPython" -c 'from importlib.metadata import version; from allonym import PrivacyGateway; print(version("allonym"))'
"$VenvPython" -m allonym --help
"$VenvPython" -m allonym --describe
"$VenvPython" -B -m allonym doctor
```

### Windows PowerShell

<!-- pgw-install-smoke: library-windows -->
```powershell
$ErrorActionPreference = 'Stop'
$Python = if ($env:ALLONYM_PYTHON) { $env:ALLONYM_PYTHON } else { 'python' }
$Source = 'allonym==0.8.1'
& $Python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
$VenvPython = Join-Path $PWD '.venv\Scripts\python.exe'
& $VenvPython -m pip install --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
& $VenvPython -c 'from importlib.metadata import version; from allonym import PrivacyGateway; print(version("allonym"))'
if ($LASTEXITCODE -ne 0) { throw 'import failed' }
& $VenvPython -m allonym --help
if ($LASTEXITCODE -ne 0) { throw 'help failed' }
& $VenvPython -m allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe failed' }
& $VenvPython -B -m allonym doctor
if ($LASTEXITCODE -ne 0) { throw 'doctor failed' }
```

## Первый запуск после установки

Для настройки используйте абсолютный путь `VenvPython` из примера установки
в venv. Создайте это окружение, даже если CLI уже установлен через pipx.
Перейдите в новый пустой локальный каталог под управлением владельца.
На Windows проверьте ACL каталога до запуска, чтобы доступ к профилю был
ограничен владельцем. Используйте доверенную локальную учётную запись с
[поддерживаемым системным keyring](SECURITY.md#key-handling-and-rotation).
Оба примера используют одни и те же синтетические данные и профиль подписи.

Сохраните следующий код как `setup-example.py` в пустом каталоге. Он создаёт
профиль подписи в отдельном каталоге, YAML детектора и входной текст. YAML
с проверкой только EMAIL предназначен для этой синтетической проверки.
Для своих документов выберите подходящую конфигурацию детектора. Код
инициализации использует внутренний модуль подписи установленной версии.
Запустите его один раз.

```python
from pathlib import Path

from allonym.signing_keys import SigningKeys

root = Path.cwd()
profile = root / "signing-profile"
profile.mkdir(mode=0o700)
keys = SigningKeys(profile)
keys.activate(keys.stage_rotation())

(root / "entities.yaml").write_text("enabled_regex_types: [EMAIL]\n", encoding="utf-8")
(root / "input.txt").write_text("Contact user@example.com", encoding="utf-8")
```

В Bash выполните `"$VenvPython" setup-example.py`, в PowerShell —
`& $VenvPython setup-example.py`. Продолжайте после успешной инициализации.

Если активного ключа шифрования манифеста ещё нет, создайте его один раз.
В Bash выполните `"$VenvPython" -m allonym key create`, в PowerShell —
`& $VenvPython -m allonym key create`. Существующий ключ используйте повторно.
Храните профиль, ключи и артефакты локально. При последующем восстановлении
указывайте тот же профиль.

### CLI

Команды выполняют локальное восстановление с защищённым текстом в роли
ответа. Сетевой запрос не нужен. Если используете CLI из pipx, можете заменить
запуск `VenvPython -m allonym` на путь `Allonym` из примера установки через pipx.

Linux (Bash)

```bash
set -e
"$VenvPython" -m allonym prepare "$PWD/input.txt" --out "$PWD/cli-artifacts" \
  --signing-profile "$PWD/signing-profile" --config "$PWD/entities.yaml"
"$VenvPython" -m allonym restore "$PWD/cli-artifacts/prompt.txt" \
  --route "$PWD/cli-artifacts/route.json" --signing-profile "$PWD/signing-profile" \
  --out "$PWD/restored.txt"
cmp "$PWD/input.txt" "$PWD/restored.txt"
```

Windows (PowerShell)

```powershell
$ErrorActionPreference = 'Stop'
$Root = $PWD.Path
$ProfileDir = Join-Path $Root 'signing-profile'
$Entities = Join-Path $Root 'entities.yaml'
$InputFile = Join-Path $Root 'input.txt'
$Artifacts = Join-Path $Root 'cli-artifacts'
$Restored = Join-Path $Root 'restored.txt'
& $VenvPython -m allonym prepare $InputFile --out $Artifacts --signing-profile $ProfileDir --config $Entities
if ($LASTEXITCODE -ne 0) { throw 'prepare failed' }
& $VenvPython -m allonym restore (Join-Path $Artifacts 'prompt.txt') `
    --route (Join-Path $Artifacts 'route.json') --signing-profile $ProfileDir --out $Restored
if ($LASTEXITCODE -ne 0) { throw 'restore failed' }
if ((Get-FileHash $InputFile).Hash -ne (Get-FileHash $Restored).Hash) {
    throw 'Unexpected restored text'
}
```

### Library API

Сохраните как `library-example.py` в том же каталоге и запустите
`"$VenvPython" library-example.py` в Bash или
`& $VenvPython library-example.py` в PowerShell. При успехе скрипт печатает
`Round trip OK` и освобождает рабочие артефакты через `discard`.

```python
from pathlib import Path

from allonym import GatewayConfig, PrivacyGateway

root = Path.cwd()
original = (root / "input.txt").read_text(encoding="utf-8")
gateway = PrivacyGateway(
    GatewayConfig(
        signing_profile_dir=root / "signing-profile",
        entities_config_path=root / "entities.yaml",
        workspace_dir=root / "api-artifacts",
    )
)
prepared = gateway.prepare(original)
try:
    # Use the protected text as a synthetic local reply.
    if prepared.token_count != 1 or "user@example.com" in prepared.text:
        raise RuntimeError("Unexpected protected text")
    restored = gateway.restore(prepared.text, context=prepared.context)
    if restored.text != original:
        raise RuntimeError("Unexpected restored text")
    print("Round trip OK")
finally:
    gateway.discard(prepared.context)
```

При пропуске профиля подписанная операция завершится ошибкой, даже если
пользовательский профиль уже существует. Подготовка также требует доступный
YAML детектора. В обоих примерах он указан явно. См. [ADR-659](ADR-659-installed-profile.md).

<!-- pgw-section: maintenance -->
## Обновление и удаление

Используйте переменные из соответствующего примера установки. Выполняйте
только нужные команды. В конце каждого блока обслуживания есть команда удаления пакета.

- **Переустановка той же версии.** Для CLI команда `pipx reinstall allonym`
  использует сохранённый источник. Для библиотеки удалите Allonym и повторите
  команду `pip install` с прежним значением `Source` в том же venv.
- **Смена версии.** Следуйте [инструкции по обновлению](#candidate-upgrade) ниже.

При удалении пакета ключи, конфигурация и пользовательские файлы сохраняются.
При смене установленного пакета сохраняйте управляемый владельцем профиль
подписи, ключ в keyring и локальные пары артефактов. Запишите версию и SHA исходников
источника, затем проверьте `--describe` и синтетическое восстановление с тем
же профилем и ключом после смены. Переустановка пакета не переносит архивы
и не создаёт резервную копию ключа; не используйте `allonym key create --force`
как шаг обновления. Локальная проверка и restore показаны в
[CLI-сценарии](../examples/06_cli_round_trip.ru.md).

<a id="candidate-upgrade"></a>

### Проверка обновления с 0.8.0 до 0.8.1 Beta

Откройте новую оболочку в пустом каталоге. Используйте отдельный тестовый
профиль и синтетические данные. Для pipx задайте пути **до установки 0.8.0**
и сохраните их до конца проверки. Окружение самого pipx не изолирует
приложения. Выберите блок для своей оболочки.

```bash
export PIPX_HOME="$PWD/.pipx-home"
export PIPX_BIN_DIR="$PWD/.pipx-bin"
export PIPX_MAN_DIR="$PWD/.pipx-man"
```

```powershell
$env:PIPX_HOME = Join-Path $PWD '.pipx-home'
$env:PIPX_BIN_DIR = Join-Path $PWD '.pipx-bin'
$env:PIPX_MAN_DIR = Join-Path $PWD '.pipx-man'
```

Для исходной установки в примере pipx или venv выше замените значение
`Source` на `allonym==0.8.0`. Восстановите ответ по синтетической паре
артефактов версии 0.8.0. Сохраните ответ и результат для сравнения.
Оставьте профиль по исходному пути и используйте те же ключи и артефакты.

В той же оболочке верните `Source="allonym==0.8.1"` в Bash или
`$Source = 'allonym==0.8.1'` в PowerShell. Дальше выполните только шаги
для выбранного способа установки.

- **pipx.** Выполните только команду удаления ниже, затем повторите только
  команду `pipx install` выше, сохранив новое значение `Source`. Проверьте
  версию 0.8.1 той же командой `pipx list --short`. Используйте пути
  `Allonym` и `Pgw` из примера установки.
- **venv.** Выполните только команду обновления ниже в том же окружении.
  Подтвердите версию 0.8.1 по метаданным библиотеки, как показано выше.
  Используйте абсолютные пути к `allonym` и `pgw` в том же каталоге,
  что и `VenvPython`. На Windows файлы называются `allonym.exe` и `pgw.exe`.

Запустите обе команды с `--describe`. Восстановите сохранённый ответ в новый
файл и сравните с исходным результатом. Подготовьте новый синтетический
пример в отдельном каталоге артефактов и восстановите его по ещё одному
свободному пути. Сравните результат с исходным текстом. Закройте тестовую
оболочку после проверки.

Если вы переходите с 0.7.0, учтите изменения, внесённые в версии 0.8.0.

- **Настройки детектора и маршрутизации.** Явно выбирайте существующий
  профиль подписи и указывайте YAML детектора при подготовке. В каждом файле
  настроек используйте одно отображение в UTF-8. Удалите повторяющиеся и
  неизвестные ключи, разверните слияния `<<`, удалите рекурсивные ссылки и
  исправьте типы полей. Заключите в кавычки строки, которые YAML иначе
  прочитает как значения другого типа. Для файла с настройками по умолчанию
  используйте `{}`. Опустите `rules` или замените `rules: null` на
  `rules: {}`. Для встроенных правил опустите `--routing` или задайте
  `GatewayConfig.routing_config_path=None`. Явно выбранный отсутствующий,
  нечитаемый или некорректный файл маршрутизации вызывает ошибку
  конфигурации до публикации артефактов. См. [ADR-660](ADR-660-routing-config.md)
  и [правила публичной диагностики](ADR-661-configuration-diagnostics.md).
- **Восстановление обычного текста.** Ответ и восстановленный текст
  ограничены 524 288 байтами (512 КиБ) каждый в кодировке UTF-8. Лимиты
  действуют для подписанных и явно выбранных старых маршрутов в строгом и
  мягком режимах. При отказе новый открытый текст не записывается. Для
  структурированных форматов действуют собственные лимиты.
  См. [ADR-669](ADR-669-plain-text-restore-limits.md).
- **Цифровые PDF.** Используйте временный каталог, локальность которого
  Allonym может подтвердить. При отказе проверки подготовка остановится до
  чтения PDF. Проверьте локальный запуск и сверьте всю страницу и транскрипт
  перед подтверждением. См. [ADR-657](ADR-657-local-digital-pdf-temp.md).
- **Документы YAML.** Каждый вызов подготовки повторно использует
  проверенное входное дерево и независимо проверяет сериализованный
  защищённый YAML. Формат документа и входные лимиты определяет
  [ADR-440](ADR-440-structured-yaml.md). См. [ADR-682](ADR-682-yaml-prepare.md).

### pipx, Linux

<!-- pgw-install-smoke: maintain-cli-linux -->
```bash
set -e
"$PipxPython" -m pipx reinstall allonym
"$Allonym" --describe
"$Pgw" --describe
"$PipxPython" -m pipx uninstall allonym
```

### pipx, Windows PowerShell

<!-- pgw-install-smoke: maintain-cli-windows -->
```powershell
& $PipxPython -m pipx reinstall allonym
if ($LASTEXITCODE -ne 0) { throw 'pipx reinstall failed' }
& $Allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe after reinstall failed' }
& $Pgw --describe
if ($LASTEXITCODE -ne 0) { throw 'compatibility describe after reinstall failed' }
& $PipxPython -m pipx uninstall allonym
if ($LASTEXITCODE -ne 0) { throw 'pipx uninstall failed' }
```

### Library, Linux

<!-- pgw-install-smoke: maintain-library-linux -->
```bash
set -e
"$VenvPython" -m pip install --upgrade --index-url https://pypi.org/simple "$Source"
"$VenvPython" -m pip uninstall --yes allonym
```

### Library, Windows PowerShell

<!-- pgw-install-smoke: maintain-library-windows -->
```powershell
& $VenvPython -m pip install --upgrade --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed' }
& $VenvPython -m pip uninstall --yes allonym
if ($LASTEXITCODE -ne 0) { throw 'pip uninstall failed' }
```

<!-- pgw-section: troubleshooting -->
## Проверка и troubleshooting

- `allonym --describe` — актуальные команды/параметры; `pgw` остаётся
  совместимым алиасом. Каталог здесь не копируется.
- Doctor печатает закрытый отчёт из [ADR-113](ADR-113-safe-doctor.md). WARNING
  keyring не доказывает ошибку установки: predicate не обещает unlock или
  наличие ключа. Используйте безопасный системный backend по [security guide](SECURITY.md),
  без обхода allowlist. Не прикладывайте конфигурацию, credentials и окружение.
- Read-only относится к диагностическим проверкам, конфигурации и keyring;
  стандартный import-cache CPython может записываться при обычном запуске.
  Для исключения этих записей используйте `-B` перед `-m`, как в venv-примере.
- Если `allonym` не найден, используйте вычисленный путь `Allonym`, а не случайный
  одноимённый executable из другого Python. Для library запускайте именно
  `VenvPython`; pipx не добавляет API в окружение вашего приложения.
- Unsupported Python: установите 3.11/3.12 и создайте новое окружение, не
  меняя системные пакеты. Причина missing-dependency FAILURE выясняется по
  состоянию выбранного окружения; не отключайте TLS или security controls.
- В опубликованной 0.8.1 Beta задайте `Source` как `allonym[ocr]==0.8.1`
  для локального OCR или `allonym[pdf]==0.8.1` для цифрового PDF. Профили
  этого пакета описаны по тегу [v0.8.1](https://github.com/MRDK80/allonym/tree/v0.8.1),
  условия установки — в [карте зависимостей](DEPENDENCIES.ru.md).

После установки — [синтетический quickstart](../examples/01_quickstart.py)
и [examples epic #96](https://github.com/MRDK80/allonym/issues/96).
Для полного примера checkout examples нужен отдельно: wheel не обещает
установку repository examples. Ключи создаются только вашим явным действием.

<a id="document-formats"></a>

## Поддерживаемые профили исходного кода

Матрица относится к исходному коду на
[`3376a65`](https://github.com/MRDK80/allonym/commit/3376a658757c0e757d9aca3054472f5f05e49261).
Для расширенных профилей установите wheel или sdist, собранный из ревизии
с их поддержкой. Выбирайте вход явно и сверяйте возможности установленной
команды через `allonym --describe`.
В [#726](https://github.com/MRDK80/allonym/issues/726) проверили круговое
восстановление для CSV/TSV, Office и PDF, а также отдельно замерили
извлечение и детекцию на документах и растровых входах.

| Вход | Дополнение | Поддерживаемый профиль и результат |
| --- | --- | --- |
| Текст, JSON, YAML | Базовая установка | Текст или явно заданный структурированный формат. Для восстановления используйте тот же подписанный контекст. |
| CSV, TSV | Базовая установка | Одна строгая таблица UTF-8 с заголовками. Сохраняйте все значения и их порядок в защищённом ответе. [CSV](ADR-596-strict-csv.md), [TSV](ADR-597-strict-tsv.md). |
| DOCX | Базовая установка | Минимальный пакет из трёх частей, абзацы и прямоугольные таблицы верхнего уровня. После сверки можно передавать защищённый текст. Защищённый и восстановленный DOCX остаются локальными. [ADR-722](ADR-722-docx-tables.md). |
| XLSX | Базовая установка | От одного до восьми видимых текстовых листов с последовательными именами от `Sheet1` до `Sheet8`. Сверяйте защищённую проекцию JSON. Файлы книги остаются локальными. [ADR-723](ADR-723-local-xlsx-sheets.md). |
| PNG/JPEG | `ocr` | Одно изображение с печатным RU/EN до 10 МиБ, 4096 пикселей на сторону и 12 млн пикселей. Требуется локальный Tesseract. Сверяйте растр и транскрипт. Восстанавливается текст. [Настройка OCR](image-ocr.md). |
| Цифровой PDF | `pdf` | От одной до восьми страниц, фиксированный шрифт и одна видимая колонка RU/EN на страницу. Лимиты на документ — 10 МиБ входа, 128 КиБ транскрипта, 8 МиБ предпросмотра и 10 секунд на процесс обработки. Сверяйте каждую страницу. Восстанавливается текст. [ADR-724](ADR-724-multipage-digital-pdf.md). |
| PDF-скан | `ocr` | Один полноразмерный JPEG baseline на страницу. Требуется локальный Tesseract. Сверяйте страницы по порядку. Восстанавливается текст. [ADR-737](ADR-737-page-by-page-pdf-scan-ocr.md). |

У PDF-сканов нет фиксированного предела страниц, таймауты применяются к
каждой из них: 10 секунд на декодирование и 15 на OCR. Лимит снимка
входа — 64 МиБ, рабочих файлов активного OCR — 128 МиБ, полного
транскрипта и защищённого текста — по 512 КиБ UTF-8. Лимиты 4096 пикселей
на сторону и 12 млн пикселей действуют на страницу. Для каждой страницы
канонический одностраничный PDF на входе декодера ограничен 10 МиБ, а
транскрипт — 128 КиБ UTF-8. Обоим режимам PDF и
OCR изображений нужен проверенный локальный временный каталог. Для окна
сверки CLI требуется Tk.
Выбирайте режим PDF по профилю источника. PDF с текстом и сканами в одном
файле находится за пределами этих профилей. Неверный режим приводит к отказу.

Открывайте подписанные архивы соответствующей командой восстановления.
DOCX из абзацев сохраняет маршрут 2.5, DOCX с таблицами использует 2.7.
XLSX с одним листом сохраняет маршрут 2.6, с несколькими — 2.8 и номера
листов с единицы в защищённой проекции JSON. Храните `route.json`,
`route.json.sig` и `manifest.json` вместе. Для доверенного профиля подписи
и артефактов используйте отдельные каталоги без вложения одного в другой.
Для восстановления архива нужен ключ Fernet,
которым он зашифрован. Повторное сохранение в редакторе Office может
вывести файл за пределы профиля или изменить защищённую проекцию.

См. [примеры по форматам](../examples/README.ru.md#document-formats) и
[итоги приёмки установленных пакетов с отдельными замерами извлечения и детекции](https://github.com/MRDK80/allonym/issues/726#issuecomment-8283363238).

<!-- pgw-section: evidence -->
## Evidence

В [отчёте о выпуске 0.8.0](https://github.com/MRDK80/allonym/issues/691#issuecomment-8228389842)
приведены результаты установки wheel и sdist с PyPI в чистые venv на Linux
и Windows. Для автономной проверки на Windows файлы скачали на Linux.

Проверка инструкции выполняет отмеченные блоки Bash и PowerShell в отдельных
чистых каталогах. Установщик может обращаться к сети. Команда `doctor`
ограничивается проверками без записи. Отдельная проверка #112 устанавливает
wheel и sdist, собранные из проверяемого коммита. Фиксируйте SHA, задания CI
и результаты отдельно для PR и для коммита после слияния.

Smoke ожидает каждый native блок не более 600 секунд, без автоматических
повторов. Cleanup process group/tree выполняется best-effort; это не hard
watchdog или атомарная гарантия PID identity. При timeout сценарий не считается
успешным; `cleanup-status.txt` сохраняет результат. На Windows исход очистки
дерева остаётся непроверенным, особенно если shell уже завершился: требуется
разобрать этот отказ до нового прогона, а не считать его успешным cleanup.

Получение пакетов не заявляется полностью offline. После установки зависимостей
отдельные синтетические tests quickstart/scenarios запрещают сеть и реальный
keyring, используют временные home/workspace и ключ в памяти. Они не доказывают
готовность реального vault. См. tests в [индексе примеров](../examples/README.md).
