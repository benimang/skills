# 型号推导规则

## 1. 目标格式

```text
汽车品牌 主车型 年份范围
```

示例：

```text
Toyota Tacoma 2005-2015
Honda Civic 2012-2018
Tesla Model Y 2025-2027
Ram 1500 2009-2019
```

- 英文、单空格。
- 年份升序；连续年份合并为区间。
- 单年份写 `2026`，不写 `2026-2026`。
- 开放年份保留 `2026+`。
- 没有年份就不写年份，不要补 `Unknown`。

## 2. 主车型：保留什么

保留官方基础车系名，以及属于车型名的核心字母/数字代号：

```text
F-150, F-250, F-350, F-550
Silverado, Silverado 1500, Silverado 2500, Silverado 3500
Sierra, Sierra 1500, Sierra 2500, Sierra 3500
Ram 1500, Ram 2500, Ram 3500
C/K, S10, Colorado, Canyon
CX-5, CX-9, CX-30, CX-50, CX-90
CR-V, HR-V
ID.4, ID. Buzz
bZ4X, 4Runner
Model 3, Model Y, Model S, Model X
EV6, EV9
```

判断标准：**去掉这个词以后，车型名会变成另一个车系或变成无意义字符串，就保留。**

## 3. 主车型：去掉什么

### 3.1 配置/等级

```text
SE, SEL, XSE, XLE, LE, EX, EX-L, LX, Sport, RS, Plaid,
Calligraphy, Lariat, XLT, XL, Z71, AT4, AT4X, TRD, TRD Pro,
SR, SR5, Limited, Classic, LD, HD, Rlin, ST, ST-Line,
Willys, Rubicon, Mojave, Sahara, Summit, Overland, Denali,
Preferred, Touring, Premium, S, SV, SL, SXT, GT, R/T
```

### 3.2 车身/门数

```text
Sedan, Coupe, Hatchback, Pickup, Truck, Sport Utility, SUV,
4-Door, 2-Door, Crew Cab, Extended Cab, Regular Cab,
Mini Passenger Van, Van
```

### 3.3 驱动/发动机/变速箱

```text
2WD, 4WD, AWD, FWD, RWD,
1.5L, 2.0L, 2.4L, 2.5L, 3.6L, V6, V8, I4, Hybrid, PHEV, Diesel
```

注意：`Hybrid`/`PHEV`/`EV` 只有在**不是车型名一部分**时才去掉。见第 5 节。

### 3.4 代际/年款/营销词

```text
Juniper, Highland, Refresh, New, Next-Gen,
JL, JK, JT, WK2, WL,
10th Gen, 11th Gen, 4th Gen, Eighth Generation,
OEM, OEM Style, Factory, Custom Fit
```

### 3.5 适配说明

```text
with Fender Flares, without Fender Flares, w/o Fender,
No Drill, No Drilling Required, Set of 4, 4PCS, 2PCS,
Front & Rear, Front and Rear, Mud Flaps, Splash Guards,
Accessories, Protect Paint, All-Weather, Flexible
```

### 3.6 排除性从句

`Not for ...`、`Not Fit ...`、`Doesn't Fit ...`、`Excl. ...`、`Except ...`、`Won't Fit ...` 里的车型、配置、年份都不参与推导。

## 4. 复合车系名：按“最基础名”处理

用户已确认：以下复合名取最基础名。

| 原标题 | 型号里的车型 |
|---|---|
| Mustang Mach-E | Mustang |
| Grand Highlander | Highlander |
| Corolla Cross | Corolla |
| Range Rover Velar | Range Rover |
| Range Rover Sport | Range Rover |
| Range Rover Evoque | Range Rover |
| Land Cruiser Prado | Land Cruiser |
| Discovery Sport | Discovery |
| Bronco Sport | Bronco |
| Rogue Sport | Rogue |
| Outlander Sport | Outlander |
| Model Y Juniper | Model Y |
| Model Y L / Model YL | Model Y |
| Model 3 Highland | Model 3 |
| F-150 Lightning | F-150 |
| Blazer EV | Blazer |
| Equinox EV | Equinox |
| Silverado EV | Silverado |
| Grand Cherokee L | Grand Cherokee |
| Wrangler JL / JK | Wrangler |
| Sierra 1500 Limited | Sierra 1500 |
| Silverado 1500 LD | Silverado 1500 |
| Ram 1500 Classic | Ram 1500 |

**例外：以下 Grand 是独立车系，保留 Grand。**

```text
Grand Cherokee
Grand Caravan
Grand Wagoneer
```

**例外：EV 是车型名本身，保留。**

```text
Kia EV6
Kia EV9
```

## 5. 品牌规则

- 品牌用汽车品牌，不用卖家品牌。
- 拆字/错拼先还原：`Toy-OTA`→Toyota、`Ho-nda`→Honda、`G-MC`→GMC、`Do-dge`→Dodge、`Fo-rd`→Ford、`Maz-da`→Mazda、`Niss-an`→Nissan、`Je-ep`→Jeep、`Chry-sler`→Chrysler、`Hyu-ndai`→Hyundai、`Volks-wagen`→Volkswagen、`Hum-mer`→Hummer。
- 缩写：`Chevy`→Chevrolet、`VW`→Volkswagen。
- 车型为 `Ram 1500/2500/3500` 时，品牌统一为 `Ram`，即使标题写 `Dodge Ram`。
- 标题没品牌时，按车型知识补全；不确定就留空。

品牌还原详见 `brand-aliases.md`。

## 6. 多车型规则

用户已确认：**只取第一个车型**。

```text
2021-2023 Chevy Suburban/Tahoe
→ Chevrolet Suburban 2021-2023
```

```text
2023-2025 2026 bZ4X /Subaru Solterra
→ Toyota bZ4X 2023-2026
```

```text
2011-2017 Chrysler Town & Country, 11-19 Dodge Grand Caravan
→ Chrysler Town & Country 2011-2017
```

**同一车型后续重复出现时，合并它的年份**（不要因为第二次出现就丢掉）：

```text
2009-2018 Dodge Ram 1500，2019 Ram 1500 Classic
→ Ram 1500 2009-2019
```

```text
2014-2018 GMC Sierra 1500 / Sierra 1500 Limited 19
→ GMC Sierra 1500 2014-2019
```

```text
2014-18 Chevrolet Silverado 1500, 2019 Silverado 1500 LD
→ Chevrolet Silverado 1500 2014-2019
```

不同车型的年份不要合并：

```text
2015-2022 Chevy Colorado / 2015-2022 GMC Canyon
→ Chevrolet Colorado 2015-2022
```

## 7. 年份规则

### 7.1 提取

1. 先把 `–`、`—`、`−` 统一成 `-`。
2. 展开区间：`2019-2026`、`2014-18`、`11-19`、`01-06`、`99-06`。
3. 收集单年份：`2026`、`2027`。
4. 合并、去重、升序。
5. 连续年份合并为区间；真断档用逗号保留：`2022-2024, 2026`。

### 7.2 两位年份补全

| 写法 | 展开 |
|---|---|
| 99-06 | 1999-2006 |
| 01-06 | 2001-2006 |
| 11-19 | 2011-2019 |
| 11-18 | 2011-2018 |
| 15-19 | 2015-2019 |
| 14-18 | 2014-2018 |
| 19（Limited/Classic 后） | 2019 |

规则：`90-99` → 19xx；`00-35` → 20xx。

### 7.3 倒序/乱序

一律升序：

```text
2023 2022 2021 2020 → 2020-2023
2024-2020 → 2020-2024
2026-2020 → 2020-2026
2017-2014 → 2014-2017
```

### 7.4 必须忽略的假年份

- 零件号：`CMFJE2001` 里的 `2001`、`110065-120065` 里的 `2006`、`110092-120185` 里的 `2018`。
- 尺寸：`12 × 8.5 In` 里的 `12`。
- 排量：`1.5L`、`2.4L`、`3.6L`。
- 车型代号里的数字：`F-150`、`CX-30`、`ID.4`、`Silverado 1500`。

### 7.5 异常年份

- 某一年与主年份群差距超过 8 年，且整个跨度超过 12 年 → 判为疑似误写，**留空并报告**，不要自动修正。
- 例：`Ford F150 Lightning 2026 2005 2024 2023 2022` 里的 `2005` 疑似 `2025` 误写。
- 排除性从句里的年份不算：`2019-2025 ... (Not Fit for 2021 RAV4 Prime)` → `2019-2025`。

## 8. 空值与低置信度

| 情况 | 处理 |
|---|---|
| 有车型、无年份 | 写 `品牌 车型`，报告“缺年份” |
| 无任何车型（通用挡泥板、尺寸件） | 型号留空，报告“无车型” |
| 品牌无法确定 | 留空，报告“品牌不确定” |
| 年份矛盾/疑似误写 | 留空，报告“年份疑似错误” |
| 第一个车型无法确定 | 留空，报告“多车型归属不清” |

## 9. 回写约束

- 只写空的型号字段。
- 已有型号默认跳过。
- CSV 只替换型号字段的字符区间，保留 BOM、CRLF、分隔符、引号和其他字段原始字节。
- 写后逐字段比对；任何非型号字段变化立即中止。
- JSON 保持键顺序和其他值不变，按原缩进重新序列化。
