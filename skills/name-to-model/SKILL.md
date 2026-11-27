---
name: name-to-model
description: 从产品名称推导汽车型号（汽车品牌 + 主车型 + 年份范围），自动识别 CSV/JSON，原地只回填空的“型号/model”字段。Use when the user provides an Amazon or auto-parts listing file (CSV or JSON) and asks to infer, derive, or fill the 型号/model field from 产品名称/title/product name, including requests such as “根据产品名称推导型号”“补齐型号列”“name to model”.
---

# Name to Model

把商品标题里的适配信息（汽车品牌、主车型、年份）压缩成 `品牌 主车型 年份范围`，例如：

```text
A-Premium Mud Flaps for Toyota Tacoma 2005-2015 Pickup, With Fender Flares
→ Toyota Tacoma 2005-2015
```

只写空的型号字段，其他字段一个字节都不改。

## 工作流

以下命令都在**技能目录**（本 `SKILL.md` 所在目录）执行；如果当前目录不是技能目录，用脚本的绝对路径。

1. **识别格式与字段**
   - 去掉 BOM/空白后，首字符是 `[` 或 `{` → JSON；否则 CSV。
   - CSV 自动探测编码（`utf-8-sig` / `utf-8` / `gb18030`）、分隔符、引号。
   - 字段名匹配：
     - 产品名称：`产品名称`、`产品名`、`商品名称`、`标题`、`名称`、`title`、`product_name`、`product_title`、`name`
     - 型号：`型号`、`型号(Model)`、`model`、`model_name`、`vehicle_model`
   - 如果找不到型号字段，或找到多个同权候选，**停下来问用户**，不要猜。
   - 字段明确时直接继续，不要重复确认。

2. **预检**
   ```bash
   python scripts/name_to_model.py inspect <文件>
   ```
   输出格式、编码、字段映射、总行数、型号为空的行、疑似问题（无年份、多车型、品牌缺失、年份倒序、零件号陷阱）。

3. **逐行推导**
   - 优先用 `scripts/name_to_model.py derive <文件> --out .model-draft.json` 生成草稿。
   - **必须人工复核草稿**，尤其是 `confidence != high` 的行；按 `references/model-rules.md` 和 `references/brand-aliases.md` 修正。
   - 低置信度行留空，不要强行写。

4. **回写**
   ```bash
   python scripts/name_to_model.py apply <文件> .model-draft.json
   ```
   - 只填空的型号；已有值默认跳过（`--overwrite` 才覆盖）。
   - CSV 用字段级 span 替换，保留 BOM、CRLF、分隔符、引号和所有其他字段原始字节。
   - JSON 保持键顺序和值不变，按原缩进风格重新序列化。
   - 写前快照、写后逐字段校验；任何非型号字段变化都会中止写入，源文件保持不变。

5. **报告**
   ```bash
   python scripts/name_to_model.py report <文件>
   ```
   输出：已填/留空行数、唯一型号数、留空清单（行号 + 名称）、缺年份清单、重复型号清单。

## 推导规则摘要

完整规则见 `references/model-rules.md`。

- **格式**：`品牌 主车型 年份范围`，英文、单空格。
- **品牌**：用汽车品牌，不用卖家品牌（A-Premium、MIALUTY 等）；还原拆字/错拼（`Toy-OTA`→Toyota、`G-MC`→GMC、`Chevy`→Chevrolet）；名称没品牌时按车型补全。
- **主车型**：保留官方基础车系和核心代号（`F-150`、`Silverado 1500`、`CX-5`、`CR-V`、`ID.4`、`bZ4X`、`EV6/EV9`）；去掉配置、车身、驱动、排量、代际和变体后缀。
- **多车型**：只取第一个车型；同一车型后续重复出现时合并其年份。
- **年份**：展开区间 → 去重 → 升序 → 连续合并；两位年份补全世纪；单年份保留；`2026+` 保留；真断档用逗号保留。
- **忽略**：零件号里的假年份（`CMFJE2001`、`110065-120065`）、排除性从句里的年份（`Not Fit for 2021 ...`）。
- **空值**：有车型无年份 → 写 `品牌 车型` 并报告；无车型（通用挡泥板）→ 留空并报告。
- **低置信度**：年份明显矛盾、疑似误写、无法确定第一个车型 → 留空并报告。

## 禁止

- 不要修改产品名称、价格、ASIN、卖家等任何其他字段。
- 不要覆盖已有型号，除非用户明确要求。
- 不要用卖家品牌代替汽车品牌。
- 不要为了“填满”而猜低置信度行。
- 不要把 `Set of 4`、`Front & Rear`、`with Fender Flares`、`No Drill` 写进型号。
