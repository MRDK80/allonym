# Allonym

[English](https://github.com/MRDK80/allonym/blob/main/README.md) | [Русский](https://github.com/MRDK80/allonym/blob/main/README.ru.md)

Translation of: README.md  
Reviewed against commit: a2897b46bc9b8a03f191e2511dfb223a63354629
Translation status: current

Локальный CLI-инструмент и библиотека для безопасной подготовки корпоративных
текстов перед ручной передачей во внешнюю языковую модель. Работает полностью
локально: обнаруживает ПДн и секреты, заменяет их токенами вида `[TYPE_N]`,
шифрует карту соответствий, проверяет подготовленный текст и восстанавливает
исходные значения после получения ответа LLM.

Английский README — каноническая точка входа в рамках поэтапной миграции.
Связанные руководства пока могут оставаться на русском; сообщения CLI теперь
на английском;
[языковая policy](https://github.com/MRDK80/allonym/blob/main/docs/LANGUAGE_POLICY.md) определяет границы миграции.
Ссылка на документ не означает, что он уже переведён.

Для индивидуальных пользователей и небольших команд, работающих локально
перед ручной передачей текста LLM. Оператор проверяет защищённый текст и
оставляет материал для восстановления в локальной системе.

## Статус

Реализованы этапы Э1–Э8 и стабильный библиотечный API: локальная детекция,
псевдонимизация, подготовка артефактов, независимая валидация, строгое
восстановление ответа и управление ключом.

[Allonym 0.8.1 Beta](https://github.com/MRDK80/allonym/releases/tag/v0.8.1) исправляет
команду установки в описании пакета. CLI и Library API остались такими же,
как в версии 0.8.0.

Если вы переходите с 0.7.0, проверьте настройки YAML детектора и маршрутизации.
При восстановлении обычного текста ответ и результат могут занимать до 512 КиБ
каждый в UTF-8. См. [инструкцию по обновлению](https://github.com/MRDK80/allonym/blob/main/docs/INSTALLATION.ru.md#candidate-upgrade)
и [список изменений](https://github.com/MRDK80/allonym/blob/main/CHANGELOG.md).

<!-- pgw-section: protection-boundary -->
## Границы защиты

Инструмент выполняет псевдонимизацию, а не гарантированную анонимизацию.

Что он даёт:

- исходные значения шифруются локально; открытых значений нет в
  `manifest.json`, `route.json` и служебном отчёте;
- ответ внешней модели считается недоверенным входом: `restore` классифицирует
  токены и по умолчанию работает в строгом режиме;
- контекст восстановления, манифест и ключевой материал не передаются
  внешнему обработчику; отправляйте только предназначенный ему защищённый
  текст, а не весь подготовленный payload;
- Ed25519 подтверждает подлинность route 2.0 и связывает его с выбранным манифестом по SHA-256.

Чего он не даёт:

- возможны пропуски чувствительных данных: детекция использует regex, словари и опциональный локальный NER, поэтому неизвестные
  классы данных могут остаться необнаруженными;
- многострочные секреты и пароли вне keyword-паттернов не распознаются;
- косвенная идентификация по комбинации обезличенных полей не предотвращается;
- целую подписанную пару можно повторно предъявить в том же профиле доверия;
- результат `restore` содержит открытый текст и требует той же защиты, что и
  исходный документ.

Полная модель угроз — [`docs/SECURITY.md`](https://github.com/MRDK80/allonym/blob/main/docs/SECURITY.md), краткая
навигация — [`docs/threat-model.md`](https://github.com/MRDK80/allonym/blob/main/docs/threat-model.md). Поддерживаемые
сущности и ограничения детектора — [`docs/detection.md`](https://github.com/MRDK80/allonym/blob/main/docs/detection.md).

## Поддерживаемые форматы

Здесь описаны возможности этой ревизии исходного кода.
В [#726](https://github.com/MRDK80/allonym/issues/726) проверили профили
таблиц, Office и PDF и провели замеры локального OCR. Для опубликованного
пакета 0.8.1 Beta используйте документацию по тегу [v0.8.1](https://github.com/MRDK80/allonym/tree/v0.8.1).

- Текст, JSON и YAML, а также строгое круговое восстановление поддерживаемых
  таблиц CSV и TSV.
- Минимальный DOCX с абзацами и простыми прямоугольными таблицами,
  XLSX с одним–восемью видимыми текстовыми листами. Защищённые файлы
  Office остаются локально.
- PNG/JPEG и PDF-сканы с одним полноразмерным JPEG на страницу.
  Дополнение `ocr` устанавливает зависимости Python. Локальный Tesseract
  устанавливается отдельно.
- Цифровые PDF до восьми страниц с фиксированным текстовым профилем
  через дополнение `pdf`.

Перед подтверждением сравните полный растр изображения или каждой страницы
PDF с транскриптом. OCR может искажать и пропускать текст даже при высокой
уверенности. Передавайте только защищённый текст после отдельной сверки.

См. [матрицу форматов и ограничения](https://github.com/MRDK80/allonym/blob/main/docs/INSTALLATION.ru.md#document-formats),
[Library API](https://github.com/MRDK80/allonym/blob/main/docs/LIBRARY_API.md),
[примеры по форматам](https://github.com/MRDK80/allonym/blob/main/examples/README.ru.md#document-formats)
и [настройку локального NER](https://github.com/MRDK80/allonym/blob/main/docs/local-ner.md).

## Требования

- Python 3.11 или новее; в CI поддерживаются и проверяются 3.11 и 3.12
- Linux: `gnome-keyring` или другой SecretService-совместимый демон
- macOS: Keychain (backend поддерживается; macOS не входит в CI matrix)
- Windows: Windows Credential Vault

Ключ шифрования хранится только в системном keyring. В headless-среде нужна
активная сессия keyring (`dbus-run-session` и `gnome-keyring-daemon`);
подробности — в [`docs/SECURITY.md`](https://github.com/MRDK80/allonym/blob/main/docs/SECURITY.md).

Backend выбирается средствами библиотеки `keyring`: Allonym использует
`keyring.get_keyring()` и проверяет выбранный класс по allowlist безопасных
системных backend до обращения к ключам. Переменная `PGW_KEYRING_BACKEND`
в Allonym не поддерживается.

<!-- pgw-section: installation -->
## Установка

Для CLI используйте pipx с Python 3.11 или 3.12. После публикации
[версии 0.8.1 Beta на PyPI](https://pypi.org/project/allonym/0.8.1/)
выполните эти команды в Linux с установленными pipx и `python3.12`.

```bash
pipx install --python python3.12 --index-url https://pypi.org/simple "allonym==0.8.1"
allonym --help
allonym doctor
```

Если `allonym` ещё не доступен в PATH, используйте путь, показанный pipx.
[Полная инструкция](https://github.com/MRDK80/allonym/blob/main/docs/INSTALLATION.ru.md) содержит отдельные Linux/Windows
PowerShell команды без изменения shell profile, bootstrap pipx, Library API
через venv/pip, обновление, удаление и безопасную диагностику.

Для разработки и quality gate используйте [CONTRIBUTING.md](https://github.com/MRDK80/allonym/blob/main/CONTRIBUTING.md).
Карта зависимостей и дополнений `dev`, `ocr` и `pdf` — в
[руководстве по зависимостям](https://github.com/MRDK80/allonym/blob/main/docs/DEPENDENCIES.ru.md). Продуктовых NER/proxy/provider extras нет.

## Первый запуск

В [инструкции первого запуска](https://github.com/MRDK80/allonym/blob/main/docs/INSTALLATION.ru.md#первый-запуск-после-установки) показаны CLI и Library API из пустого каталога. Подготовка использует явно выбранный профиль подписи и YAML детектора. Для восстановления укажите тот же профиль.

Из checkout репозитория также можно запустить [пример quickstart](https://github.com/MRDK80/allonym/blob/main/examples/01_quickstart.py). Для конкретного старого неподписанного архива с проверенным происхождением укажите `--legacy-unsigned` при вызове CLI restore. Режим принимает route версий 1.0–1.2.

## CLI

| Команда | Назначение |
|---------|------------|
| `allonym detect` | Диагностика: метаданные найденных сущностей без исходных значений |
| `allonym prepare` | Подготовка `prompt.txt`, `manifest.json` и `route.json` |
| `allonym restore` | Восстановление исходных значений из ответа LLM |
| `allonym key` | Управление ключом: `create`, `status`, `rotate` |

Для рабочих документов подготовьте подходящий YAML детектора `entities.yaml`.
В сквозном цикле CLI и библиотека получают путь к нему явно.

```bash
allonym prepare --signing-profile ./signing-profile --config ./entities.yaml input.txt --out ./pgw_out
# Вручную проверьте весь ./pgw_out/prompt.txt перед отправкой внешней модели.
# Передайте только проверенный текст,
# ответ сохранить в llm_reply.txt
allonym restore --signing-profile ./signing-profile llm_reply.txt --route ./pgw_out/route.json --out restored.txt
```

После успешной подготовки локально просмотрите `prompt.txt` перед любой
передачей: детектор может пропустить чувствительный контекст. Если prepare
вернул `PENDING` (код 2) или `BLOCKED` (код 3), пригодный комплект артефактов
не создан; ничего не отправляйте. Локально оцените вход и остановитесь либо
исправьте его перед новым prepare. Флага одобрения `PENDING` в CLI нет.
Полный синтетический сценарий просмотра, локального переноса каталога и
восстановления приведён в [CLI-примере](https://github.com/MRDK80/allonym/blob/main/examples/06_cli_round_trip.ru.md),
переустановка и обновление — в [инструкции](https://github.com/MRDK80/allonym/blob/main/docs/INSTALLATION.ru.md).

Строгий режим включён по умолчанию: неизвестный или искажённый токен вызывает
отказ с кодом 5, и файл результата не создаётся. Мягкий режим включается
только явным `--lenient` и не делает ответ модели доверенным.

Единственный источник актуального синтаксиса команд и параметров —
`allonym --describe`; интерактивные подсказки дают `allonym --help` и
`allonym <команда> --help`. Команда `pgw` остаётся совместимым алиасом минимум
для первых трёх опубликованных релизов Allonym; удаление требует отдельного решения.
Проверяемый сквозной сценарий с флагами, кодами
завершения и различиями Bash и PowerShell —
[`examples/06_cli_round_trip.md`](https://github.com/MRDK80/allonym/blob/main/examples/06_cli_round_trip.md). Ротация
ключа — [`examples/05_key_rotation.md`](https://github.com/MRDK80/allonym/blob/main/examples/05_key_rotation.md). Коды
возврата, режимы восстановления и классификация токенов —
[`docs/ARCHITECTURE.md`](https://github.com/MRDK80/allonym/blob/main/docs/ARCHITECTURE.md).

<!-- pgw-section: library -->
## Библиотечное использование

Ниже схема для уже настроенного keyring с существующим ключом. `text` и
`external_processor` предоставляет приложение.

```python
from pathlib import Path
from allonym import GatewayConfig, PrivacyGateway

gateway = PrivacyGateway(GatewayConfig(
    signing_profile_dir=Path("signing-profile"),
    entities_config_path=Path("entities.yaml"),
))

prepared = gateway.prepare(text, correlation_id="req-1")
# Вручную проверьте весь prepared.text. Продолжайте только если его можно отправить.
response_text = external_processor(prepared.text)
restored = gateway.restore(response_text, context=prepared.context)

gateway.discard(prepared.context)
```

`prepare` возвращает защищённый текст и непрозрачный контекст восстановления.
`restore` проверяет целостность защищённых артефактов до возврата открытого
текста. Артефакты удаляет потребитель вызовом `discard`. Полный контракт —
[`docs/LIBRARY_API.md`](https://github.com/MRDK80/allonym/blob/main/docs/LIBRARY_API.md), формат токенов —
[`docs/token-format.md`](https://github.com/MRDK80/allonym/blob/main/docs/token-format.md).

Схема не гарантирует успешную очистку при отказе приложения; ограничения
cleanup и остальные гарантии определены в библиотечном контракте.

При восстановлении обычного текста ответ и результат могут занимать до
524 288 байт UTF-8 каждый. CLI учитывает BOM входного файла или stdin.
Подробнее в [ADR-669](https://github.com/MRDK80/allonym/blob/main/docs/ADR-669-plain-text-restore-limits.md).

## Примеры

Воспроизводимые сценарии и требования к их запуску собраны в
[`examples/README.md`](https://github.com/MRDK80/allonym/blob/main/examples/README.md): минимальный round-trip, полный
цикл с несколькими типами сущностей, блокировка секрета, недоверенный ответ
модели, ротация ключа и сквозной сценарий CLI.

<!-- pgw-section: limitations -->
## Известные ограничения

- Глубина ротации ограничена одним retired-ключом (ADR-23): после второй
  ротации манифесты самого старого поколения не читаются.
- Токены не стабильны между запусками: нумерация ведётся внутри одного
  документа, поэтому `[EMAIL_1]` в разных запусках может означать разные
  значения.
- `allonym detect` — диагностика, а не разрешение на отправку исходного текста.
- Статус `PENDING` не является мягким `OK`: ручная проверка не может
  экспортировать артефакт, который prepare отказался создавать.
- Защита от TOCTOU при перезаписи требует отдельного подтверждения тестами и
  аудитом реализации.

## Разработка

Обязательный локальный quality gate, модель ветвления, политика версий Python
и требования к отчётности — в [`CONTRIBUTING.md`](https://github.com/MRDK80/allonym/blob/main/CONTRIBUTING.md).

Не добавляйте в репозиторий реальные корпоративные данные. В примерах
используйте только синтетические значения: `user@example.com`, `192.0.2.10`,
`2001:db8::1`, `+7 900 000-00-00`. Политика репозитория и порядок сообщения об
уязвимостях — [`SECURITY.md`](https://github.com/MRDK80/allonym/blob/main/SECURITY.md); техническая модель угроз —
[`docs/SECURITY.md`](https://github.com/MRDK80/allonym/blob/main/docs/SECURITY.md).

## Документация

| Документ | Содержание |
|----------|------------|
| [`docs/ARCHITECTURE.md`](https://github.com/MRDK80/allonym/blob/main/docs/ARCHITECTURE.md) | Конвейер, модель данных, форматы артефактов, коды возврата |
| [`docs/LIBRARY_API.md`](https://github.com/MRDK80/allonym/blob/main/docs/LIBRARY_API.md) | Публичный API, жизненный цикл контекста, исключения |
| [`docs/SECURITY.md`](https://github.com/MRDK80/allonym/blob/main/docs/SECURITY.md) | Модель угроз, границы доверия, обращение с ключом |
| [`docs/detection.md`](https://github.com/MRDK80/allonym/blob/main/docs/detection.md) | Поддерживаемые сущности и ограничения детектора |
| [`docs/token-format.md`](https://github.com/MRDK80/allonym/blob/main/docs/token-format.md) | Синтаксис токенов, нумерация, поведение при восстановлении |
| [`docs/DECISIONS.md`](https://github.com/MRDK80/allonym/blob/main/docs/DECISIONS.md) | Журнал архитектурных решений (ADR) |
| [`examples/README.md`](https://github.com/MRDK80/allonym/blob/main/examples/README.md) | Индекс воспроизводимых примеров |
| [`CONTRIBUTING.md`](https://github.com/MRDK80/allonym/blob/main/CONTRIBUTING.md) | Definition of Done, quality gate, модель ветвления |

Языковая модель и правила синхронизации — в
[Language policy](https://github.com/MRDK80/allonym/blob/main/docs/LANGUAGE_POLICY.md).

## Лицензия

MIT — см. [`LICENSE`](https://github.com/MRDK80/allonym/blob/main/LICENSE).
