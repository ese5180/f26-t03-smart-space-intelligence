# 打印提交说明（RPL，Towne 167）

按 RPL 3D 打印页面的要求准备：<https://meamlabs.engineering.upenn.edu/rapid-prototyping-lab/makerfleet/>

## 文件

| 文件 | 用途 |
|---|---|
| `zhaiwy_ESE5180_Base.STL` | 底壳，3D 打印 |
| `zhaiwy_ESE5180_Lid.STL` | 盖板，3D 打印 |
| `zhaiwy_ESE5180_LaserLid_mm.dxf` | 亚克力盖板，激光切割（给朋友，不交给 RPL 打印） |

文件名符合 `PennKey_CourseCode_filename.STL` 的命名规定。单位都是毫米。

## 邮件

- 收件人：print3d@seas.upenn.edu
- 标题：`zhaiwy_ESE5180_VoiceNode`
- 附件：上面两个 STL
- 正文（可直接复制）：

```
Hi RPL staff,

Attached are two PLA parts for my ESE 5180 project (voice node enclosure):
  zhaiwy_ESE5180_Base.STL  (86 x 42 x 36 mm)
  zhaiwy_ESE5180_Lid.STL   (86 x 42 x 2 mm)

Requested settings:
  Material: PLA
  Layer height: 0.2 mm
  Walls/perimeters: 3
  Infill: 20%
  Supports: none
  Orientation: Base open side up (as exported), Lid flat (as exported)
  Brim: optional

I will come by during staffed hours to confirm the print in person.

Thanks!
```

## 规定要点

- 只能在有人值班时打印。交文件后要**本人去 RPL 和工作人员确认**，才会开始打印或排进队列。
- 也可以用 U 盘或 SD 卡当面交文件。
- 页面写的使用对象是修相关课程的学生（例如 MEAM 1010、2010）。ESE 5180 是否在范围内，先发邮件确认。

## 打印参数（已写进邮件）

- PLA，层高 0.2 mm，3 圈外壁，填充 20%，不加支撑。
- 底壳按导出的方向打：开口朝上。USB 开口 A 的顶边和 U 形槽 B 的顶边都是 12 mm 宽的桥接，不需要支撑。
- 盖板平放打印。

## 装配用料

- 4-40 铜螺母 ×4（RPL 有备货）：压进底壳四角的 Ø4.2 孔，用 GM Lab 的手动压床。
- 4-40 × 1/4″ 螺丝 ×4：固定盖板。
- 4-40 × 3/8″ 螺丝 + 螺母 ×4：固定扬声器。盖板上是长圆孔，左右各有 ±1 mm 的调节余量。
- 2 mm 双面泡棉胶：垫在 XIAO 麦克风下面，中间打孔对准底板上的 Ø2.2 麦克风孔。

## 激光盖板

- `zhaiwy_ESE5180_LaserLid_mm.dxf` 只有一个 `CUT` 图层，全部是切割线，单位毫米。外形 86 × 42 mm，原点在左下角。
- 螺丝孔按 RPL 推荐的 4-40 通孔尺寸画：0.103″，约 2.62 mm。切缝会让孔稍微变大。
- 导入激光软件时选毫米单位。如果对方软件默认英寸，外形应显示为 3.386 × 1.654 in。

## 待确认

- 扬声器安装孔距现在是估计值 62 × 22 mm，孔径要 ≥ 2.9 mm。实测后改 `../cad/build_enclosure.py` 里的 `SPK_HOLES`，重新生成即可。

## 重新生成

```bash
pip install -r ../cad/requirements.txt
python ../cad/build_enclosure.py --pennkey zhaiwy --out .
```
