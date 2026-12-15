# 第一阶段：官方 PDF 离线验收

2026-12-15T13:08:12+08:00 · Python 3.12.10 · pypdf 6.21.1 · pypdfium2 5.15.2 · Pillow 13.0.0 · numpy 2.5.2

## 逐份实测

| PDF | 页 | 原生 / OCR / 无文本 | OCR 尝试 / 出错 | 字符 | 导航来源 | 标题 / 编号引用 | 检索词（来源页） | Top 4 名次 |
|---|---:|---:|---:|---:|---|---:|---|---:|
| 1607.06450v1.pdf | 14 | 14 / 0 / 0 | 0 / 0 | 46007 | PDF 书签 | 21 / 0 | extremely large distributed models（p.2） | 1 |
| 1706.03762v1.pdf | 15 | 15 / 0 / 0 | 0 / 0 | 36839 | PDF 书签 | 24 / 36 | while also improving model（p.2） | 1 |
| 1706.03762v1_img.pdf | 15 | 0 / 15 / 0 | 15 / 0 | 35609 | 正文识别 | 20 / 14 | while also improving model（p.2） | 1 |
| 1910.02054v3.pdf | 24 | 24 / 0 / 0 | 0 / 0 | 67031 | PDF 书签 | 43 / 26 | training with speed and（p.2） | 1 |
| 2002.04745v2.pdf | 17 | 17 / 0 / 0 | 0 / 0 | 81550 | 正文识别 | 13 / 0 | those parameters can make（p.2） | 1 |
| 209_Emergent_Abilities_of_Larg.pdf | 30 | 30 / 0 / 0 | 0 / 0 | 92077 | PDF 书签 | 30 / 0 | will consider the following（p.2） | 1 |
| 2201.11903v6.pdf | 43 | 43 / 0 / 0 | 0 / 0 | 135697 | PDF 书签 | 37 / 0 | Introduction Math Word Problems（p.2） | 1 |
| 2203.02155v1.pdf | 68 | 68 / 0 / 0 | 0 / 0 | 181756 | PDF 书签 | 56 / 0 | often outputs from each（p.2） | 1 |
| 2205.14135v2.pdf | 34 | 34 / 0 / 0 | 0 / 0 | 108037 | PDF 书签 | 33 / 93 | FlashAttention Memory Hierarchy with（p.2） | 1 |
| 2206.07682v2.pdf | 30 | 30 / 0 / 0 | 0 / 0 | 94023 | PDF 书签 | 30 / 0 | will consider the following（p.2） | 1 |
| 2210.02414v2.pdf | 56 | 56 / 0 / 0 | 0 / 0 | 183053 | PDF 书签 | 70 / 0 | Language Ability Evaluation Bias（p.2） | 1 |
| 2211.05100v4.pdf | 73 | 73 / 0 / 0 | 0 / 0 | 200775 | PDF 书签 | 85 / 0 | BigScience Workshop Xiangru Tang（p.2） | 1 |
| 2212.04356v1.pdf | 28 | 28 / 0 / 0 | 0 / 0 | 111861 | 正文识别 | 28 / 0 | Robust Speech Recognition via（p.2） | 2 |
| 2304.08485v2.pdf | 25 | 25 / 0 / 0 | 0 / 0 | 90920 | PDF 书签 | 18 / 63 | reporting impressive performance compared（p.2） | 1 |
| 2305.14314v1.pdf | 26 | 26 / 0 / 0 | 0 / 0 | 87852 | PDF 书签 | 29 / 73 | which declares which response（p.2） | 1 |
| 2305.18290v3.pdf | 27 | 27 / 0 / 0 | 0 / 0 | 93163 | PDF 书签 | 31 / 51 | optimizes for human preferences（p.2） | 未中 |
| 2307.09288v2.pdf | 77 | 77 / 0 / 0 | 0 / 0 | 260475 | PDF 书签 | 31 / 0 | Reinforcement Learning with Human（p.2） | 2 |
| 2310.06825v1.pdf | 9 | 9 / 0 / 0 | 0 / 0 | 24814 | PDF 书签 | 10 / 29 | released under the Apache（p.2） | 1 |
| 2406.14491v2.pdf | 22 | 22 / 0 / 0 | 0 / 0 | 87828 | PDF 书签 | 24 / 0 | develop the instruction synthesizer（p.2） | 1 |
| 2407.21783v3.pdf | 92 | 92 / 0 / 0 | 0 / 0 | 356390 | PDF 书签 | 99 / 0 | Finetuned Multilingual Long context（p.2） | 1 |
| 2412.15115v2.pdf | 26 | 26 / 0 / 0 | 0 / 0 | 94918 | 正文识别 | 22 / 0 | increasingly visible through the（p.2） | 1 |
| 2412.19437v1.pdf | 53 | 53 / 0 / 0 | 0 / 0 | 150256 | PDF 书签 | 55 / 0 | Extremely Memory Saving with（p.2） | 1 |
| 2501.12948v2.pdf | 86 | 86 / 0 / 0 | 0 / 0 | 255920 | PDF 书签 | 63 / 0 | which prevents the exploration（p.2） | 1 |
| 333078981_693988129081760_4712707815225756708_n.pdf | 27 | 27 / 0 / 0 | 0 / 0 | 88081 | 正文识别 | 26 / 0 | Approach Our training approach（p.2） | 1 |
| language_understanding_paper.pdf | 12 | 12 / 0 / 0 | 0 / 0 | 40493 | PDF 书签 | 13 / 71 | supervised approach for language（p.2） | 1 |
| N19-1423.pdf | 16 | 16 / 0 / 0 | 0 / 0 | 64158 | 正文识别 | 22 / 0 | right language model pre（p.2） | 1 |
| UnderstandingDeepLearning_02_09_26_C.pdf | 541 | 537 / 0 / 4 | 4 / 0 | 1311452 | PDF 书签 | 181 / 0 | even more important and（p.3） | 1 |

导入并核对副本 27/27 份，共 1486 页、4381035 字符。原生 1467 页，尝试 OCR 19 页、采用 15 页、报错 0 页，无文本 4 页。OCR 结果按实际采用的文本来源统计，未测字错率。

导航调用及锚点范围检查完成 27 份，27 份有标题；共 1114 个标题（其中 298 个仅定位到页）、456 个可定位编号引用。未测试界面点击或人工核对标题语义。

每份检索第 1–32 页（不足则到末页），范围合计 683 页，不代表逐页召回。取第 2 页起正文首个连续四英文词组（首词至少 4 字母，其余至少 3）检索。BM25、子词向量和 RRF 同时有正分的文档 27 份，其中启用本地 LSA 27 份；核对 108 条引句。原块且引句含词组（忽略大小写、折叠空白）Top 1 命中 24、Top 4 命中 26，分母为 27。这是原文回查，不是独立标注的问答准确率。

## 局部引用图谱

| 范围 | 节点 | 有参考段 | 边 | 标题 / arXiv ID | 弱连通分量 | 孤立 | 核心候选 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 所有成功导入文件 | 27 | 27 | 96 | 61 / 35 | 2 | 1 | 5 |
| 排除扫描副本与教材 | 25 | 25 | 91 | 57 / 34 | 1 | 0 | 5 |

按文件内容标识建图，不合并不同版本。核对边两端及来源页、块、逐字引句；仅匹配参考文献区，未命中不等于未引用。

## 示例召回

| 文件 | 查询 | 返回页（排名顺序） | 首条块 | 首条预览节选 |
|---|---|---|---|---|
| 1706.03762v1.pdf | 训练使用了什么 GPU？ | 7, 8, 7, 2 | p7b1 | A P100 GPUs. For our base models using the hyperparameters described throughout the paper, each training step took about 0.4 |
| 1706.03762v1.pdf | 优化器 Adam 的参数是什么？ | 7, 5, 8, 2 | p7b1 | 300,000 steps or 3.5 days. 5.3 Optimizer We used the Adam optimizer [18] withβ1 = 0.9,β2 = 0.98 andϵ = 10−9. We varied the le |
| 1706.03762v1.pdf | English German BLEU score | 7, 8, 1, 9 | p7b1 | es accuracy and BLEU score. 6 Results 6.1 Machine Translation On the WMT 2014 English-to-German translation task, Our big tra |
| 1706.03762v1.pdf | multi-head attention | 4, 2, 2, 4 | p4b1 | s the model to jointly attend to information from different representation subspaces at different positions. With a single at |
| 1706.03762v1.pdf | learning rate warmup schedule | 7, 7, 6, 9 | p7b1 | ithβ1 = 0.9,β2 = 0.98 andϵ = 10−9. We varied the learning rate over the course of training, according to the formula: |
| 1706.03762v1_img.pdf | 训练使用了什么 GPU？ | 7, 8, 2, 1 | p7b1 | A P100 GPUs. For our base models using the hyperparameters described throughout the paper， each training Step t00k about 0， 4 |
| 1706.03762v1_img.pdf | 优化器 Adam 的参数是什么？ | 7, 2, 9, 8 | p7b1 | Optimizer 10 一 9， We varied the learning We used the Adam optimizer with， 31 = 0.9， 02 = 0.98 and = rate over the course Of t |
| 1706.03762v1_img.pdf | English German BLEU score | 8, 7, 8, 1 | p8b1 | r achieves better BLEU scores than previous state-of-the-art models on the EngIi sh-t0-German and EngIish-t0-French newstest2 |
| 1706.03762v1_img.pdf | multi-head attention | 3, 4, 2, 2 | p3b1 | Add & Norm Feed Forward Nx Add & Norm Multi-Head Attention Positional Encoding lnput Embedding lnputs Output Probabilities So |
| 1706.03762v1_img.pdf | learning rate warmup schedule | 7, 7, 9, 8 | p7b1 | cp—num ， 5 五 7 丿一 7 · warmup—stcps 一 （3） This corresponds tO increasing 山 e learning rate linearly for the first 伊、 m ' u 尸一 |
| 1706.03762v1.pdf | 比较两篇论文的 Transformer encoder architecture | 10, 2, 1, 2 | p10b1 | in encoder-decoder architectures with multi-headed self-attention. For translation tasks, the Transformer can be trained sig |
| N19-1423.pdf | 比较两篇论文的 Transformer encoder architecture | 1, 9, 4, 3 | p1b1 | RT, which stands for Bidirectional Encoder Representations from Transformers. Unlike recent language repre- sentation models |

示例同样限页，每篇最多四段；节选取首条焦点附近并折叠空白。只检查引句可溯源，不以候选返回代替相关性或答案判定。

## 隔离与校验

临时 DesktopStore；科研导入、导航和图谱不限页。Python 网络审计拦截 0 次；仅使用本机 Windows OCR，不调用模型。前后比较 PDF 文件名、字节数、mtime_ns 和 SHA-256，差异 0 项。用时 127.5 秒。

运行前样本清单 SHA-256：`ffd694ad98bc1d24e274135f401f26c5eb3c9d7caf583aec286685fbd13bd89b`（按文件名 casefold 排序，每行内容摘要、两个空格、文件名、LF，UTF-8）。

异常 0 项。

## 复验和质量边界

在安装桌面依赖的 Python 3.12 环境中运行 `python -I -B -X utf8 examples/contest_corpus_check.py "<官方样本目录>"`。原块探针取自原文，考察能否检索回来，不等同于自然语言问答正确率。`2305.18290v3.pdf` 的探针未进入前四。

`2307.09288v2.pdf` 及 `UnderstandingDeepLearning_02_09_26_C.pdf` 分别触发了 pypdf 的 5000 次 Form XObject 处理上限，部分表单绘制内容可能被跳过。教材四页没有提取到文本。扫描件数字、公式需人工核对。样本中没有 `1706.03762v7.pdf`；模拟版本用例不能当作官方 v7 → v1 真实验收。
