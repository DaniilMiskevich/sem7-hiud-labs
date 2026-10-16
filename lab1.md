# ЛР № 1. Развертывание виртуализированной инфраструктуры и распределенного кластера NoSQL СУБД MongoDB

**План выполнения на хосте CachyOS (Arch Linux) с гипервизором QEMU/KVM**

> Относительно методички меняется только «обвязка» гипервизора: VMware Workstation Pro → QEMU/KVM + libvirt + virt-manager, VMDK → QCOW2, VMware Tools → virtio-win Guest Tools. Гостевая ОС остаётся Windows Server 2022, поэтому шаги внутри гостя (пп. 4.3–4.7) выполняются практически дословно — ниже они приведены полностью для самодостаточности.
>
> Примерное время выполнения: 2–3,5 часа.

## 0. Общие сведения

### 0.1. Целевая схема стенда (всё внутри одной ВМ)

```
   mongosh / Compass (клиент)
              │
              ▼
     mongos :27017  (Query Router, без своих данных)
              │
              ├──► cfgRepl :27019 (Config Server) ──► диск D: (CFG_DATA,  5 ГБ)
              │
              ├──► rsSh1  :27018 (Shard 1)       ──► диск E: (SHARD1_DATA, 10 ГБ)
              └──► rsSh2  :27020 (Shard 2)       ──► диск F: (SHARD2_DATA, 10 ГБ)
```

### 0.2. Соответствие инструментов

| Методичка (VMware) | Наш вариант (CachyOS) |
|---|---|
| VMware Workstation Pro 17 | QEMU/KVM + libvirt + virt-manager |
| Диск VMDK, single file, thin | QCOW2 (один файл, тонкая провизия) |
| Контроллер NVMe | SATA AHCI (драйвер входит в Windows) или virtio |
| Сеть NAT | сеть `default` (NAT, 192.168.122.0/24) libvirt |
| VMware Tools | virtio-win Guest Tools + QEMU Guest Agent |
| Windows Server 2022, MongoDB 7.0/8.0, mongosh | без изменений |

### 0.3. Требования к хосту

- CPU с Intel VT-x / AMD-V; ОЗУ ≥ 8 ГБ (рекомендуется 16);
- свободное место: ~6 ГБ под ISO + диски ВМ (thin, реально займут ~10–15 ГБ из максимум 60 ГБ).

---

## Часть 1. Пошаговый план

### Шаг 1. Подготовка хоста

**1.1.** Проверка аппаратной виртуализации:

```bash
lscpu | grep -iE 'vmx|svm'      # флаг должен присутствовать
ls -l /dev/kvm                  # устройство должно существовать
```

Если `/dev/kvm` нет — включите виртуализацию в UEFI/BIOS хоста.

**1.2.** Установка пакетов:

```bash
sudo pacman -S --needed qemu-full libvirt virt-manager virt-viewer dnsmasq edk2-ovmf virtio-win
```

*Примечания:* `virtio-win` ставит ISO с драйверами в `/usr/share/virtio/virtio-win.iso`; если pacman предложит заменить `iptables` на `iptables-nft` — соглашайтесь.

**1.3.** Запуск демона, сеть NAT, права:

```bash
sudo systemctl enable --now libvirtd.service
sudo virsh net-autostart default
sudo virsh net-start default 2>/dev/null || true
sudo usermod -aG libvirt "$USER"     # затем перелогиниться
sudo virt-host-validate qemu         # проверить: критичные пункты — PASS
```

✔ **Контрольная точка:** `virsh net-list` показывает сеть `default` в состоянии `active`; `virsh list --all` работает без sudo.

### Шаг 2. ISO-образы

- **Windows Server 2022 Standard Evaluation (x64) ISO** (~5.4 ГБ) — Microsoft Evaluation Center («Download the ISO»), например `SERVER_EVAL_x64FRE_en-us.iso`;
- **virtio-win.iso** — уже установлен пакетом (см. шаг 1.2).

```bash
sudo mkdir -p /var/lib/libvirt/iso
sudo cp ~/Downloads/SERVER_EVAL_x64FRE_en-us.iso /var/lib/libvirt/iso/
```

### Шаг 3. Виртуальные дисковые накопители (аналог п. 4.2)

Четыре диска: системный 35 ГБ, Config DB 5 ГБ, Shard 1 — 10 ГБ, Shard 2 — 10 ГБ:

```bash
sudo mkdir -p /var/lib/libvirt/images/mongodb-lab1
sudo qemu-img create -f qcow2 /var/lib/libvirt/images/mongodb-lab1/system.qcow2   35G
sudo qemu-img create -f qcow2 /var/lib/libvirt/images/mongodb-lab1/cfgdata.qcow2  5G
sudo qemu-img create -f qcow2 /var/lib/libvirt/images/mongodb-lab1/shard1.qcow2   10G
sudo qemu-img create -f qcow2 /var/lib/libvirt/images/mongodb-lab1/shard2.qcow2   10G
```

QCOW2 — точный аналог «Store virtual disk as a single file» + thin provisioning: виртуальный размер 10G, на хосте файл занимает только реально записанные данные (`sudo qemu-img info …/shard1.qcow2`).

### Шаг 4. Создание виртуальной машины (аналог п. 4.1)

Соответствие пунктам методички:

- «Custom/Advanced», «I will install the OS later» → ручная установка с ISO, без шаблонов;
- «Workstation 17.x» → чипсет q35 + свежий QEMU;
- Guest OS: Windows Server 2022 → `--os-variant win2k22`;
- имя ВМ и каталог → `--name` + `/var/lib/libvirt/images/mongodb-lab1/`;
- 2 vCPU, 4096 МБ, NAT → `--vcpus 2 --memory 4096 --network network=default`;
- NVMe-контроллер → SATA AHCI (драйвер входит в Windows; эмуляция NVMe в QEMU через libvirt настраивается неудобно и для лабораторной не нужна; вариант «на максимум» — virtio, см. примечание ниже);
- ISO с «Connect at power on» → `--disk …,device=cdrom`;
- Floppy-контроллер → в q35 отсутствует по умолчанию.

```bash
virt-install \
  --connect qemu:///system \
  --name MongoDB-Lab1-Node \
  --os-variant win2k22 \
  --machine q35 \
  --cpu host-passthrough \
  --vcpus 2 \
  --memory 4096 \
  --boot uefi \
  --graphics spice --video qxl \
  --channel spicevmc,target_type=virtio,name=com.redhat.spice.0 \
  --channel unix,target_type=virtio,name=org.qemu.guest_agent.0 \
  --network network=default,model=e1000e \
  --disk path=/var/lib/libvirt/images/mongodb-lab1/system.qcow2,format=qcow2,bus=sata \
  --disk path=/var/lib/libvirt/images/mongodb-lab1/cfgdata.qcow2,format=qcow2,bus=sata \
  --disk path=/var/lib/libvirt/images/mongodb-lab1/shard1.qcow2,format=qcow2,bus=sata \
  --disk path=/var/lib/libvirt/images/mongodb-lab1/shard2.qcow2,format=qcow2,bus=sata \
  --disk path=/var/lib/libvirt/iso/SERVER_EVAL_x64FRE_en-us.iso,device=cdrom \
  --disk path=/usr/share/virtio/virtio-win.iso,device=cdrom \
  --noautoconsole
```

*Примечания:*
- если профиль `win2k22` не распознан — `--os-variant win2k19` (на новых virt-install флаг называется `--osinfo`);
- для лучшей производительности можно задать `bus=virtio` у дисков и `model=virtio` у сети — тогда при установке Windows понадобится «Load driver» с диска virtio-win (драйвер `viostor`);
- то же самое мышью: `virt-manager` → «Create a new virtual machine» → Manual install → Microsoft Windows / Server 2022 → 4096 МБ / 2 vCPU → «Select or create custom storage» → указать созданные qcow2 → добавить остальные диски и второй CD.

Открыть консоль ВМ:

```bash
virt-manager                                                 # GUI: двойной клик по ВМ
virt-viewer --connect qemu:///system MongoDB-Lab1-Node       # или отдельное окно
```

### Шаг 5. Установка Windows Server 2022 (аналог пп. 4.3.1–4.3.2)

1. При появлении **«Press any key to boot from CD or DVD…»** — нажать любую клавишу (иначе загрузка уйдёт в UEFI Shell).
2. Редакция: **Windows Server 2022 Standard (Desktop Experience)**; тип установки — Custom; выбрать накопитель 35 ГБ (Disk 0). Установка на UEFI сама разметит системный диск как GPT.
3. После установки задать пароль `Administrator`; вход по **Ctrl+Alt+Del** — в virt-manager через меню **Send Key** (в virt-viewer — *File → Send key*).

### Шаг 6. Инициализация и форматирование томов D:, E:, F: (аналог п. 4.3.3)

PowerShell **от имени Администратора** (скрипт методички работает дословно):

```powershell
Get-Disk | Where-Object IsOffline | Set-Disk -IsOffline $false
Get-Disk | Where-Object PartitionStyle -eq 'RAW' | Initialize-Disk -PartitionStyle GPT
$d5 = Get-Disk | Where-Object { [math]::Round($_.Size / 1GB) -eq 5 } | Select-Object -First 1
New-Partition -DiskNumber $d5.Number -UseMaximumSize -DriveLetter D | Format-Volume -FileSystem NTFS -NewFileSystemLabel "CFG_DATA" -Confirm:$false
$d10 = Get-Disk | Where-Object { [math]::Round($_.Size / 1GB) -eq 10 }
New-Partition -DiskNumber $d10[0].Number -UseMaximumSize -DriveLetter E | Format-Volume -FileSystem NTFS -NewFileSystemLabel "SHARD1_DATA" -Confirm:$false
New-Partition -DiskNumber $d10[1].Number -UseMaximumSize -DriveLetter F | Format-Volume -FileSystem NTFS -NewFileSystemLabel "SHARD2_DATA" -Confirm:$false
```

(Альтернатива — оснастка `diskmgmt.msc`, как на рис. 4.1 методички.)

✔ **Контрольная точка:** в «Этот компьютер» видны D: `CFG_DATA` (5 ГБ), E: `SHARD1_DATA` (10 ГБ), F: `SHARD2_DATA` (10 ГБ).

### Шаг 7. Гостевые утилиты (аналог VMware Tools, п. 4.3.4)

В госте открыть CD-привод **virtio-win** → запустить `virtio-win-guest-tools.exe` (Typical) → перезагрузка. Устанавливаются драйверы QXL/SPICE (динамическое разрешение экрана, буфер обмена), virtio-драйверы и QEMU Guest Agent (обеспечивает корректный `virsh shutdown` с хоста).

### Шаг 8. Инсталляция MongoDB (аналог п. 4.4)

1. Скачать в госте (NAT даёт интернет; скачать: mongodb.com → Try Download → *Community Server*, *Shell (mongosh)*, *Database Tools*).
2. MSI сервера: тип **Complete**; **снять** флажок «Install MongoD as a Service» (иначе служба займёт порт 27017); **снять** «Install MongoDB Compass».
3. Установить mongosh и Database Tools (Next → Finish).
4. Добавить в PATH (PowerShell от администратора; номер версии в пути проверить!):

```powershell
[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","Machine") + ";C:\Program Files\MongoDB\Server\8.0\bin", "Machine")
```

Перезапустить консоль и проверить: `mongod --version`, `mongosh --version`.

5. Создать структуру каталогов:

```powershell
mkdir D:\data\configdb, D:\data\logs, E:\data\shard1, E:\data\logs, F:\data\shard2, F:\data\logs, C:\MongoDB\cfg, C:\MongoDB\logs
```

### Шаг 9. Конфигурационные файлы (аналог п. 4.5) — без изменений

PowerShell от администратора:

```powershell
New-Item -ItemType Directory -Path "C:\MongoDB\cfg" -Force | Out-Null

# 1. Сервер конфигурации (Config Server, порт 27019, диск D:)
@'
systemLog:
  destination: file
  path: D:\data\logs\configsvr.log
  logAppend: true
storage:
  dbPath: D:\data\configdb
net:
  port: 27019
  bindIp: 127.0.0.1
sharding:
  clusterRole: configsvr
replication:
  replSetName: cfgRepl
'@ | Out-File -FilePath "C:\MongoDB\cfg\mongod-config.cfg" -Encoding utf8

# 2. Первый шард (Shard 1, порт 27018, диск E:)
@'
systemLog:
  destination: file
  path: E:\data\logs\shard1.log
  logAppend: true
storage:
  dbPath: E:\data\shard1
net:
  port: 27018
  bindIp: 127.0.0.1
sharding:
  clusterRole: shardsvr
replication:
  replSetName: rsSh1
'@ | Out-File -FilePath "C:\MongoDB\cfg\mongod-shard1.cfg" -Encoding utf8

# 3. Второй шард (Shard 2, порт 27020, диск F:)
@'
systemLog:
  destination: file
  path: F:\data\logs\shard2.log
  logAppend: true
storage:
  dbPath: F:\data\shard2
net:
  port: 27020
  bindIp: 127.0.0.1
sharding:
  clusterRole: shardsvr
replication:
  replSetName: rsSh2
'@ | Out-File -FilePath "C:\MongoDB\cfg\mongod-shard2.cfg" -Encoding utf8

# 4. Маршрутизатор mongos (Query Router, порт 27017)
@'
systemLog:
  destination: file
  path: C:\MongoDB\logs\mongos.log
  logAppend: true
net:
  port: 27017
  bindIp: 0.0.0.0
sharding:
  configDB: cfgRepl/localhost:27019
'@ | Out-File -FilePath "C:\MongoDB\cfg\mongos.cfg" -Encoding utf8
```

| Файл | Роль | Порт | dbPath | Журнал | Replica Set |
|---|---|---|---|---|---|
| mongod-config.cfg | Config Server | 27019 | D:\data\configdb | D:\data\logs\configsvr.log | cfgRepl |
| mongod-shard1.cfg | Shard 1 | 27018 | E:\data\shard1 | E:\data\logs\shard1.log | rsSh1 |
| mongod-shard2.cfg | Shard 2 | 27020 | F:\data\shard2 | F:\data\logs\shard2.log | rsSh2 |
| mongos.cfg | Query Router | 27017 | — (без данных) | C:\MongoDB\logs\mongos.log | — |

### Шаг 10. Регистрация и запуск служб Windows (аналог пп. 4.6.1–4.6.2)

PowerShell от администратора (если PATH не подхватился — указывайте полный путь к `mongod.exe`):

```powershell
mongod.exe --config "C:\MongoDB\cfg\mongod-config.cfg" --install --serviceName "MongoDB-Config"  --serviceDisplayName "MongoDB Config Server"
mongod.exe --config "C:\MongoDB\cfg\mongod-shard1.cfg"  --install --serviceName "MongoDB-Shard1"  --serviceDisplayName "MongoDB Shard 1"
mongod.exe --config "C:\MongoDB\cfg\mongod-shard2.cfg"  --install --serviceName "MongoDB-Shard2"  --serviceDisplayName "MongoDB Shard 2"
mongos.exe --config "C:\MongoDB\cfg\mongos.cfg"         --install --serviceName "MongoDB-Router" --serviceDisplayName "MongoDB Mongos Router"

Start-Service MongoDB-Config, MongoDB-Shard1, MongoDB-Shard2
```

### Шаг 11. Инициализация репликационных наборов (аналог п. 4.6.3)

Внешние кавычки — двойные, внутренние идентификаторы — одинарные:

```powershell
mongosh --port 27019 --eval "rs.initiate({ _id: 'cfgRepl', configsvr: true, members: [{ _id: 0, host: 'localhost:27019' }] })"
mongosh --port 27018 --eval "rs.initiate({ _id: 'rsSh1', members: [{ _id: 0, host: 'localhost:27018' }] })"
mongosh --port 27020 --eval "rs.initiate({ _id: 'rsSh2', members: [{ _id: 0, host: 'localhost:27020' }] })"
```

### Шаг 12. Запуск mongos и диагностика (аналог п. 4.6.4)

Запускать маршрутизатор — только **после** успешного `rs.initiate` у cfgRepl:

```powershell
Start-Service MongoDB-Router

# 1. Статус служб
Get-Service MongoDB* | Select-Object Name, Status, DisplayName | Format-Table -AutoSize

# 2. Сетевые слушатели кластера
Get-NetTCPConnection -LocalPort 27017,27018,27019,27020 -State Listen |
  Select-Object LocalAddress, LocalPort, State | Format-Table -AutoSize

# 3. Дисковые тома
Get-Volume -DriveLetter C,D,E,F | Select-Object DriveLetter, FileSystemLabel,
  @{N='FreeGB';E={[math]::round($_.SizeRemaining/1GB,2)}},
  @{N='TotalGB';E={[math]::round($_.Size/1GB,2)}} | Format-Table -AutoSize
```

✔ **Контрольная точка** (аналог рис. 4.2): 4 службы `Running`, порты 27017–27020 в состоянии `Listen`.

### Шаг 13. Добавление шардов в кластер (аналог п. 4.6.5)

```powershell
mongosh --port 27017
```

```javascript
sh.addShard("rsSh1/localhost:27018");
sh.addShard("rsSh2/localhost:27020");
sh.status();
```

✔ **Контрольная точка** (аналог рис. 4.3): в секции `shards` — оба шарда.

### Шаг 14. Тестирование шардирования (аналог п. 4.7)

В сессии mongosh (порт 27017):

```javascript
sh.enableSharding("shopDB");
sh.shardCollection("shopDB.orders", { order_id: "hashed" });
```

Скрипт генерации 50 000 документов (PowerShell от администратора):

```powershell
@'
const bulk = [];
print("Вставка 50 000 документов в shopDB.orders...");
for (let i = 1; i <= 50000; i++) {
  bulk.push({ order_id: i, customer: "Client_" + (i % 500), amount: Math.random() * 1000, date: new Date() });
  if (bulk.length === 5000) { db.getSiblingDB("shopDB").orders.insertMany(bulk); bulk.length = 0; }
}
if (bulk.length > 0) db.getSiblingDB("shopDB").orders.insertMany(bulk);
print("Готово: 50 000 документов успешно загружены.");
'@ | Out-File -FilePath "C:\MongoDB\insert_data.js" -Encoding utf8

mongosh --port 27017 "C:\MongoDB\insert_data.js"
```

Проверка распределения:

```javascript
db.getSiblingDB("shopDB").orders.getShardDistribution();
```

✔ **Контрольная точка** (аналог рис. 4.4): документы и чанки распределены между `rsSh1` и `rsSh2` примерно поровну (~25 000 на шард).

### Шаг 15. Исследование дисковой активности с хоста (бонус QEMU)

Сопоставление дисков: `sda` = system, `sdb` = cfgdata, `sdc`/`sdd` = шарды (проверьте по путям файлов):

```bash
virsh domblklist MongoDB-Lab1-Node --details

# Счётчики I/O каждого виртуального диска (с момента старта ВМ):
watch -n 2 'virsh domblkstat MongoDB-Lab1-Node --human'

# Фактически занятое место (демонстрация thin provisioning):
sudo qemu-img info /var/lib/libvirt/images/mongodb-lab1/cfgdata.qcow2
sudo qemu-img info /var/lib/libvirt/images/mongodb-lab1/shard1.qcow2
sudo qemu-img info /var/lib/libvirt/images/mongodb-lab1/shard2.qcow2
```

При загрузке данных и миграции чанков `wr_bytes` дисков шардов (`sdc`, `sdd`) растёт на порядки быстрее, чем у диска Config Server (`sdb`) — это и есть наблюдение изолированного дискового ввода-вывода.

> Замечание: физически qcow2-файли лежат на одном носителе хоста, т. е. изоляция I/O здесь логическая (по отдельным виртуальным дискам/томам гостя). Для «честной» физической изоляции каждый qcow2 можно разместить на отдельном разделе/LVM-томе хоста.

### Шаг 16. Индивидуальное задание (раздел 5 методички)

После базового развертывания (шаги 1–13) выполните свой вариант по таблице 5.1: заменить имя БД, коллекцию, ключ шардирования, структуру документов и объём генерации. Пример для варианта 2 (IoT, 60 000):

```javascript
sh.enableSharding("iotdb");
sh.shardCollection("iotdb.readings", { device_id: "hashed" });
```

плюс соответствующие правки `insert_data.js` (коллекция `readings`, поля `device_id / timestamp / temp / humidity / battery`, цикл до 60 000).

### Шаг 17. Очистка (опционально, по завершении работ)

```bash
virsh shutdown MongoDB-Lab1-Node        # дождаться выключения (нужен guest agent из шага 7)
virsh undefine MongoDB-Lab1-Node --nvram
sudo rm -rf /var/lib/libvirt/images/mongodb-lab1
```

### Приложение А. Типовые проблемы

- `could not open /dev/kvm` — включите VT-x/AMD-V в BIOS хоста.
- `unknown OS variant win2k22` — используйте `--os-variant win2k19`.
- Загрузка уходит в UEFI Shell — не нажали клавишу на «Press any key to boot from CD…»; перезапустите ВМ и нажмите.
- Установщик Windows не видит диски (только при `bus=virtio`) — «Загрузить драйвер» → CD virtio-win (`viostor`).
- В госте нет сети при virtio-NIC — установите драйвер `netkvm` из virtio-win либо создавайте NIC с `model=e1000e`.
- Служба mongod не стартует — типовые причины: не созданы каталоги логов/dbPath; конфиг сохранён с BOM (пересохраните в UTF-8 **без** BOM); порт занят (забыт флажок службы в MSI, шаг 8.2).
- Подключение к mongos с хоста через Compass: узнать IP — `virsh domifaddr MongoDB-Lab1-Node --source arp`, в госте открыть порт `New-NetFirewallRule -DisplayName "mongos" -Direction Inbound -Protocol TCP -LocalPort 27017 -Action Allow`, строка подключения `mongodb://<IP-гостя>:27017`.

### Приложение Б. Альтернатива: тот же кластер без Windows (если допустит преподаватель)

На Arch (нативно или в Linux-госте): сервер и mongosh — из AUR (`mongodb-bin`, `mongosh-bin`) либо официальные `.tgz` с mongodb.com (распаковать в `/opt/mongodb`); `mongodb-tools` — из репозитория. Конфиги — те же YAML, но с путями `/srv/mongo/{cfg,shard1,shard2}` и `bindIp: 127.0.0.1`. Вместо служб Windows — systemd-юниты (по одному на компонент):

```ini
# /etc/systemd/system/mongod-shard1.service
[Unit]
Description=MongoDB Shard 1
After=network.target

[Service]
ExecStart=/opt/mongodb/bin/mongod --config /etc/mongo/mongod-shard1.conf
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`systemctl enable --now mongod-config mongod-shard1 mongod-shard2 mongos` — далее шаги 11–14 идентичны. Изоляция дисков — отдельные разделы/LVM-тома, смонтированные в `/srv/mongo/*`.

---

## Часть 2. Ответы на контрольные вопросы

**1. Отличия документо-ориентированной NoSQL СУБД от реляционной.**
Единица хранения — самоописываемый документ (BSON); связанные данные вкладываются друг в друга и хранятся вместе, коллекции не требуют единой жёсткой схемы (документы одной коллекции могут иметь разные поля). В РСУБД данные нормализованы в таблицы со строго фиксированной схемой, связи — через внешние ключи, выборки собираются JOIN'ами. Следствия: NoSQL гибче при изменениях структуры и естественнее масштабируется горизонтально, но допускает дублирование (денормализацию); строгая целостность и декларативный SQL — сильная сторона РСУБД.

**2. BSON и его преимущества перед JSON.**
BSON (Binary JSON) — бинарный формат сериализации документов MongoDB. Преимущества: расширенная типизация (Date, int32/int64, Decimal128, бинарные данные, ObjectId, regex, вложенные документы и массивы); быстрый обход и разбор (поля содержат тип и длину, не нужен посимвольный парсинг); компактность. При этом документ тривиально отображается в обычный JSON.

**3. Задачи mongos; почему на нём нет файлов БД.**
mongos — единая точка входа клиентов: кэширует метаданные с config-серверов, маршрутизирует запросы (точечные — на нужный шард, прочие — scatter-gather), объединяет результаты, обслуживает курсоры и транзакции, распределяет соединения. Файлов данных mongos не хранит, потому что спроектирован stateless: всё постоянное состояние находится в config-серверах и шардах — поэтому mongos можно запускать в любом количестве и перезапускать без потери данных.

**4. Роль Config Server; почему это обязательно Replica Set.**
Config-серверы хранят метаданные кластера: перечень шардов, распределение чанков, каталог баз/коллекций, ключи шардирования, состояние балансировщика — по ним mongos принимает решения о маршрутизации. Доступность метаданных критична для всего кластера, поэтому начиная с MongoDB 3.2 они разворачиваются только как репликационный набор (CSRS): одиночный сервер был бы единой точкой отказа, а реплика-сет обеспечивает выбор PRIMARY и сохранность метаданных при сбое узла.

**5. Что такое чанк; условия split и миграции.**
Чанк — непрерывный диапазон значений ключа шардирования, на которые логически нарезана шардированная коллекция; каждый чанк физически размещается ровно на одном шарде. Размер по умолчанию 128 МБ (в версиях ≥ 6.0). Split (разделение надвое, без перемещения данных) происходит, когда объём данных чанка превышает maxChunkSize и в нём достаточно документов с разными значениями ключа (иначе чанк помечается jumbo). Миграция — перенос целого чанка с одного шарда на другой, выполняется балансировщиком при перекосе распределения.

**6. Как работает балансировщик.**
Это фоновый процесс (в современных версиях исполняется на PRIMARY config-реплики, управляется через mongos). Он периодически сравнивает количество чанков по шардам и при превышении порога (зависит от числа чанков и шардов) переносит чанки с «перегруженных» шардов на «недогруженные» до выравнивания. Может останавливаться/запускаться (`sh.stopBalancer()`) и ограничиваться окном балансировки; миграции прерываются при проблемах в кластере.

**7. Range-шардирование vs hashed-шардирование.**
Range: чанки — диапазоны самих значений ключа; запросы по диапазону ключа направляются на один шард (эффективно), но монотонно растущий ключ (время, ObjectId) концентрирует всю запись в одном «горячем» чанке. Hashed: шардирование по хешу ключа — запись распределяется равномерно независимо от значений, но любой range-запрос становится scatter-gather по всем шардам. Range предпочтителен при частых выборках по диапазонам ключа с высокой кардинальностью; hashed — когда нужна равномерная запись и точечные выборки (как в данной работе).

**8. Зачем разделять хранилища метаданных и шардов по разным дискам.**
Для изоляции ввода-вывода. Config-сервер выполняет небольшие, но критичные к задержкам операции (от них зависит маршрутизация всех запросов кластера), шарды — тяжёлые потоки чтения/записи данных. На общем накопителе они конкурируют за очередь I/O: пики на шардах «тормозят» метаданные и весь кластер. Раздельные диски дают независимые латентности и профили нагрузки, раздельный мониторинг и отказоустойчивость (переполнение диска шарда не затрагивает метаданные).

**9. Что произойдет при аварийной остановке одного из шардов.**
mongos продолжит работать и обслуживать запросы к диапазонам здорового шарда. Данные и запись для чанков упавшего шарда станут недоступны: операции, попадающие в его диапазоны, возвращают ошибки, scatter-gather-запросы — ошибку либо частичный результат. В production каждый шард — репликационный набор, и при отказе узла происходит failover на secondary без потери доступности; в учебной конфигурации (одноузловые RS) данные шарда недоступны до перезапуска службы. Балансировщик прекращает миграции с участием недоступного шарда.

**10. Преимущества запуска компонентов как системных служб.**
Автозапуск при загрузке ОС, работа в фоновой сессии (процесс не привязан к консоли и не завершается при выходе пользователя), автоматический перезапуск после сбоя (recovery-политики), запуск от выделенной учётной записи с нужными привилегиями, централизованное управление и мониторинг (services.msc, `Get-Service`, журналы событий), задание зависимостей запуска. Прямой запуск из командной строки требует ручного старта, «живёт» ровно столько, сколько сессия, и не восстанавливается после сбоя. (Аналог в Linux — systemd-юниты, см. Приложение Б.)
