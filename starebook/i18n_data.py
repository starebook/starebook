"""站点分类英文名的中文对照数据。

按 `英文名<TAB>中文名` 逐行维护，避免引号转义问题；由 i18n.py 加载合并。
覆盖站点 /categories 页面常见的一级、二级分类。
"""

CATEGORY_ROWS = (
"""Arts\t艺术
Astronomy\t天文学
Biography & Autobiography\t传记与自传
Biology and other natural sciences\t生物学与其他自然科学
Business & Economics\t商业与经济
Chemistry\t化学
Children's Books\t童书
Comics & Graphic Novels\t漫画与图像小说
Computers\t计算机
Cookbooks, Food & Wine\t食谱、美食与酒
Crime, Thrillers & Mystery\t犯罪、惊悚与悬疑
Earth Sciences\t地球科学
Education Studies & Teaching\t教育研究与教学
Engineering\t工程
Erotica\t情色
Fantasy\t奇幻
Fiction\t小说
History\t历史
Housekeeping & Leisure\t家政与休闲
Jurisprudence & Law\t法学与法律
Languages\t语言
Linguistics\t语言学
Mathematics\t数学
Medicine\t医学
Nature, Animals & Pets\t自然、动物与宠物
Others\t其他
Physics\t物理
Poetry\t诗歌
Psychology\t心理学
Reference\t参考书
Religion & Spirituality\t宗教与灵性
Romance\t爱情小说
Science (General)\t科学（综合）
Science Fiction\t科幻
Self-Help, Relationships & Lifestyle\t自助、关系与生活方式
Society, Politics & Philosophy\t社会、政治与哲学
Sports, Hobbies & Games\t体育、爱好与游戏
Technique\t技术
Travel\t旅行
Architecture\t建筑
Business of Art\t艺术商业
Calligraphy\t书法
Conservation, Restoration & Care\t保护、修复与养护
Contemporary Art\t当代艺术
Dance\t舞蹈
Digital Music\t数字音乐
Fashion, Decorative Arts & Design\t时尚、装饰艺术与设计
Film\t电影
Graphic Arts\t平面艺术
History & Criticism\t历史与评论
Museums & Collections\t博物馆与收藏
Music\t音乐
Painting\t绘画
Performing Arts\t表演艺术
Photography\t摄影
Sculpture\t雕塑
Sheet music\t乐谱
Study & Teaching\t研究与教学
Techniques\t技法
Astrobiology\t天体生物学
Astronautics\t航天学
Astronomers & Astrophysicists - Biography\t天文学家与天体物理学家传记
Astronomical Star Guides\t星空观测指南
Astrophysics & Space Science\t天体物理与空间科学
Cosmology\t宇宙学
Galaxies - Astronomical Studies & Observations\t星系研究与观测
History of Astronomy\t天文学史
Outer Space - Observation & Exploration\t外层空间观测与探索
Stars - Astronomical Studies & Observations\t恒星研究与观测
The Solar System - Astronomical Studies & Observations\t太阳系研究与观测
The Universe - Astonomical Studies & Observations\t宇宙研究与观测
Artists, Architects & Photographers\t艺术家、建筑师与摄影师
Business & Finance\t商业与金融
Education Biography\t教育人物传记
Entertainment Biography\t娱乐人物传记
Essays, Journals & Letters\t随笔、日记与书信
Film, Television & Music\t影视与音乐
General & Miscellaneous Biography\t综合传记
Historical\t历史人物
Holocaust\t大屠杀
Literary Biography\t文学传记
Medical, Legal & Social Sciences\t医学、法律与社会科学
Memoir\t回忆录
Novelists, Poets & Playwrights\t小说家、诗人与剧作家
Peoples & Cultures - Biography\t民族与文化人物传记
Political\t政治人物
Religious\t宗教人物
Science, Mathematics & Technology\t科学、数学与技术
Social & Health Issues\t社会与健康议题
Sports & Adventure Biography\t体育与冒险人物传记
Theatre & Performance Art\t戏剧与表演艺术
Tragic Life Stories\t悲剧人生
True Crime\t真实犯罪
War & Espionage\t战争与间谍
Anatomy\t解剖学
Bioinformatics\t生物信息学
Biology\t生物学
Biophysics\t生物物理学
Biostatistics\t生物统计学
Biotechnology\t生物技术
Cytology\t细胞学
Ecology\t生态学
Evolution\t进化论
Genetics\t遗传学
History of Biology\t生物学史
Human Biology\t人类生物学
Marine: Aquaculture and biology\t海洋：水产养殖与生物学
Microbiology\t微生物学
Molecular\t分子生物学
Mycology\t真菌学
Paleontology\t古生物学
Pathology\t病理学
Plants: Agriculture and Forestry\t植物：农业与林业
Plants: Botany\t植物：植物学
Virology\t病毒学
Zoology\t动物学
Accounting\t会计
E-Commerce\t电子商务
Econometrics\t计量经济学
Economic Theory\t经济学理论
Economics\t经济学
History of Economics\t经济学史
Human Resources\t人力资源
Industries\t行业
Investing\t投资
Job Hunting & Careers\t求职与职业
Logistics\t物流
Management & Leadership\t管理与领导力
Markets\t市场
Mathematical Economics\t数理经济学
Personal Finance\t个人理财
Popular\t大众读物
Professional Finance\t专业金融
Project Management\t项目管理
Real Estate\t房地产
Responsibility and Business Ethics\t责任与商业伦理
Sales & Marketing\t销售与营销
Small Business\t小企业
Trading\t交易
Analytical Chemistry\t分析化学
Biochemistry\t生物化学
Chemistry - General & Miscellaneous\t化学综合
History of Chemistry\t化学史
Inorganic Chemistry\t无机化学
Microchemistry\t微量化学
Organic Chemistry\t有机化学
Physical Chemistry\t物理化学
Technical & Industrial Chemistry\t技术与工业化学
Activities, Crafts & Games\t活动、手工与游戏
Animals\t动物
Arts, Music & Photography\t艺术、音乐与摄影
Cars, Trains & Things That Go\t汽车、火车与交通工具
Comics & Graphic Novels\t漫画与图像小说
Computers & Technology\t计算机与技术
Early Learning\t早期教育
Education & Reference\t教育与参考
Fairy Tales, Folk Tales & Myths\t童话、民间故事与神话
Geography & Cultures\t地理与文化
Growing Up & Facts of Life\t成长与生活常识
Holidays & Celebrations\t节日与庆典
Humour\t幽默
Literature & Fiction\t文学与小说
Mysteries & Detective Stories\t悬疑与侦探故事
Picture Books\t绘本
Religions\t宗教
Science Fiction & Fantasy\t科幻与奇幻
Science, Nature & How It Works\t科学、自然与原理
Sports & Outdoors\t体育与户外
Alternative & Underground Comics\t另类与地下漫画
Anime & Manga\t动漫与漫画
Cartooning\t漫画绘制
Children's\t儿童
Comic Books - History & Criticism\t漫画书历史与评论
Comics & Graphic Novels - General & Miscellaneous\t漫画与图像小说综合
DC Comics & Graphic Novels\tDC 漫画与图像小说
Marvel Comics & Graphic Novels\t漫威漫画与图像小说
Mystery & Thriller Comics & Graphic Novels\t悬疑与惊悚漫画
Science Fiction, Fantasy & Horror Comics & Graphic Novels\t科幻、奇幻与恐怖漫画
Superhero Comics & Graphic Novels\t超级英雄漫画
Algorithms and Data Structures\t算法与数据结构
Applications & Software\t应用与软件
Artificial Intelligence (AI)\t人工智能
Cloud Computing\t云计算
Computer Business & Culture\t计算机商业与文化
Computer Certification & Training\t计算机认证与培训
Computer Graphics & Design\t计算机图形与设计
Computer Science\t计算机科学
Computers - General & Miscellaneous\t计算机综合
Cryptography\t密码学
Cybernetics\t控制论
Data Science\t数据科学
Databases\t数据库
Digital Photography\t数码摄影
Digital Video\t数码视频
Enterprise Computing Systems\t企业计算系统
Hardware\t硬件
Home Computer User & Beginner\t家用电脑入门
Human Computer Interaction / Interface (HCI)\t人机交互与界面
Information Systems\t信息系统
Internet & World Wide Web\t互联网与万维网
Lectures, monographs\t讲座与专著
Mac OS\tMac OS
Media\t媒体
Microsoft Windows\tWindows
Networking\t网络
New to Computing\t计算机入门
Operating Systems\t操作系统
Organization and Data Processing\t组织与数据处理
Other\t其他
PC & Video Games\t电脑与电子游戏
Professionals\t专业人士
Programming\t编程
Security\t安全
UNIX & Linux\tUNIX 与 Linux
Web Development\tWeb 开发
African\t非洲菜
American\t美式
Asian\t亚洲菜
Baking & Desserts\t烘焙与甜点
Barbecue & Grilling\t烧烤
Beginner's cookbook\t新手食谱
French\t法式
Indian & South Asia\t印度与南亚
International\t国际
Italian\t意式
Middle Eastern\t中东风味
Quick & Easy Meals\t快手餐
Special Diet\t特殊饮食
Vegetarian & Vegan\t素食与纯素
Wine & Beverages\t酒水与饮品
Action & Adventure\t动作与冒险
Anthologies\t选集
Cozy Mysteries & Amateur Sleuths\t温馨推理与业余侦探
Detective & Crime Fiction\t侦探与犯罪小说
Legal\t法律
Medical\t医学
Military Thrillers\t军事惊悚
Other Mystery Categories\t其他悬疑分类
Other Thrillers Categories\t其他惊悚分类
Police Stories\t警察故事
Psychological\t心理
Series\t系列
Short Stories\t短篇故事
Spy Stories\t间谍故事
Technothrillers\t科技惊悚
Thrillers\t惊悚
Young Adult\t青少年
Cartography\t地图学
Earth History\t地球历史
Geochemistry\t地球化学
Geodesy\t大地测量学
Geography\t地理
Geology\t地质学
Geophysics\t地球物理学
Hydrogeology\t水文地质学
Meteorology, Climatology\t气象学与气候学
Mineralogy\t矿物学
Mining\t采矿
Oceanography\t海洋学
Palaeontology\t古生物学
Rivers & Lakes\t河流与湖泊
The Environment\t环境
Volcanoes, Earthquakes & Tectonics\t火山、地震与板块构造
Academic Administration\t学术管理
Adult & Continuing Education\t成人教育与继续教育
Bilingual & Multicultural Education\t双语与多元文化教育
Digital Learning\t数字化学习
Education - General & Miscellaneous\t教育综合
Education Management & Organisation\t教育管理与组织
Educational Guidance & Counseling\t教育指导与咨询
Educational Theory, Research & History\t教育理论、研究与历史
Elementary\t小学
Higher & Further Education\t高等教育与继续教育
History of Education\t教育史
Homeschooling\t在家教育
Individual Colleges & Universities\t院校介绍
International Conferences and Symposiums\t国际会议与研讨会
Learning Experience Design\t学习体验设计
Philosophy of Education\t教育哲学
Pre-school & Early Learning\t学前与早期教育
School Education & Teaching\t学校教育与教学
Special Education\t特殊教育
Studying & Test Preparation\t学习与备考
Teaching & Teacher Training\t教学与教师培训
Teaching - Reading & Language\t阅读与语言教学
Theses abstracts\t论文摘要
Vocational\t职业教育
Aerospace Engineering\t航空航天工程
Agricultural & Food Sciences\t农业与食品科学
Automotive\t汽车
Bioengineering\t生物工程
Chemical Engineering\t化学工程
Civil & Structural Engineering\t土木与结构工程
Computer Technology\t计算机技术
Construction & Building Trades\t建筑与施工
Electrical & Electronic Engineering\t电气与电子工程
Energy & Power Resources\t能源与动力资源
Engineering - General & Miscellaneous\t工程综合
Engineering Technology\t工程技术
Environmental\t环境
Hydraulic Engineering\t水利工程
Industrial Engineering & Materials Science\t工业工程与材料科学
Mechanical Engineering & Dynamics\t机械工程与动力学
Robotics & Artificial Intelligence\t机器人与人工智能
Social & Cultural Aspects of Technology\t技术的社会与文化层面
Telecommunications\t电信
"""
"""Arts & Photography\t艺术与摄影
Comics & Manga\t漫画与动漫
Fetishes\t恋物
Love, Erotic\t情爱
LGBTQIA+\tLGBTQIA+
Drawing\t绘画
Dark Fantasy\t黑暗奇幻
Fairy Tales\t童话
High Fantasy\t史诗奇幻
Historical Fantasy\t历史奇幻
Low Fantasy\t低度奇幻
Magical Realism\t魔幻现实主义
Other Fantasy Fiction Categories\t其他奇幻小说分类
Role-Playing Game Fiction\t角色扮演游戏小说
Superhero Fiction\t超级英雄小说
Sword And Sorcery\t剑与魔法
Urban Fantasy\t都市奇幻
Adventure Stories & Action\t冒险与动作故事
American Fiction\t美国小说
Classics\t经典
Contemporary Fiction\t当代小说
Drama\t戏剧
Essays\t随笔
Family Sagas\t家族传奇
Horror\t恐怖
Literary Fiction\t文学小说
Metaphysical & Visionary\t玄学与幻想
Myths & Folklore\t神话与民俗
Nautical & Maritime Fiction\t航海与海洋小说
Novel\t长篇小说
Peoples & Cultures - Fiction\t民族与文化小说
Religious & Inspirational\t宗教与励志
War & Military Fiction\t战争与军事小说
Westerns\t西部小说
Women's Fiction\t女性小说
World Fiction\t世界小说
African History\t非洲史
American History\t美洲史
American Studies\t美国研究
Ancient History\t古代史
Archaeology\t考古学
Asian History\t亚洲史
Australian & Oceanian History\t澳大利亚与大洋洲史
Canadian History\t加拿大史
Chinese History\t中国史
Christian History\t基督教史
European History\t欧洲史
Historiography\t史学史
Indian History\t印度史
Islamic History\t伊斯兰史
Latin American History\t拉丁美洲史
Middle Ages\t中世纪
Middle Eastern History\t中东史
Military History\t军事史
Modern History\t现代史
Religious History\t宗教史
Russian & Soviet History\t俄罗斯与苏联史
World History\t世界史
Activity & Game Books\t活动与游戏书
Antiques & Collectables\t古董与收藏品
Fashion, Jewelry\t时尚与珠宝
Floral & Nature Crafts\t花卉与自然手工
Games: Board Games\t桌游
Gardening\t园艺
Glass & Metal Work\t玻璃与金属工艺
Handicraft\t手工艺
Handicraft: Cutting and Sewing\t手工艺：裁剪与缝纫
Interior Design & Decoration\t室内设计与装饰
Modelmaking\t模型制作
Papercrafts\t纸艺
Role-Playing & Fantasy Games\t角色扮演与奇幻游戏
Woodworking & Carving\t木工与雕刻
Administrative Law\t行政法
Business, Commercial & Financial Law\t商业、商事与金融法
Civil Rights Law\t民权法
Constitutional Law\t宪法
Courts & Trial Practice\t法院与审判实务
Criminal Law & Procedure\t刑法与刑事诉讼
Criminology, Forensic Science\t犯罪学与法医学
Criminology: Court. Examination\t犯罪学：法庭检验
Environmental Law\t环境法
Family Law\t家庭法
Foreign & International Law\t外国法与国际法
General & Miscellaneous Law\t法律综合
Intellectual Property\t知识产权
Labor Law\t劳动法
Law of Evidence\t证据法
Legal Reference\t法律参考
Legal Theory & Philosophy\t法律理论与哲学
Medical Law\t医疗法
Real Estate & Property Law\t房地产与财产法
Religious Law\t宗教法
Tort & Liability Law\t侵权与责任法
African Languages Reference\t非洲语言参考
Arabic And Hebrew Language Reference\t阿拉伯语与希伯来语参考
Arabic Language Reference\t阿拉伯语参考
Artificial Languages Reference\t人造语言参考
Chinese Language Reference\t汉语参考
Comparative Studies\t比较研究
Dictionaries\t词典
English as a Foreign Language & Reference\t英语作为外语与参考
Extinct languages reference\t灭绝语言参考
Finno-Ugric Group Languages Reference\t芬兰-乌戈尔语族参考
French Language Reference\t法语参考
General & Miscellaneous Languages - Reference\t语言综合参考
German Language Reference\t德语参考
Germanic Languages Reference\t日耳曼语族参考
Grammar, dictionaries & phrasebooks\t语法、词典与短语手册
Hindi Language Reference\t印地语参考
Indo-Iranian Languages reference\t印度-伊朗语族参考
Isolated Languages Reference\t孤立语言参考
Italian Language Reference\t意大利语参考
Japanese Language Reference\t日语参考
Korean Language Reference\t韩语参考
Polyglot Dictionaries\t多语词典
Portuguese Language Reference\t葡萄牙语参考
Rhetoric\t修辞学
Romance Languages Reference\t罗曼语族参考
Russian Language Reference\t俄语参考
Slavic Languages Reference\t斯拉夫语族参考
Southeast Asia languages reference\t东南亚语言参考
Spanish Language Reference\t西班牙语参考
Traditional Chinese Language Ref.\t繁体中文参考
Translation Studies\t翻译研究
Turkish Language Reference\t土耳其语参考
Applied Linguistics\t应用语言学
Historical & Comparative Linguistics\t历史与比较语言学
Linguistics\t语言学
Morphology\t形态学
Phonetics and Phonology\t语音学与音系学
Psycholinguistics\t心理语言学
Semiotics\t符号学
Sociolinguistics\t社会语言学
Stylistics\t文体学
Algebra\t代数
Analysis\t数学分析
Applied Mathematics\t应用数学
Automatic Control Theory\t自动控制理论
Combinatorics\t组合数学
Computational Mathematics\t计算数学
Computer Algebra\t计算机代数
Continued fractions\t连分数
Differential Equations\t微分方程
Discrete Mathematics\t离散数学
Dynamical Systems\t动力系统
Functional Analysis\t泛函分析
Fuzzy Logic and Applications\t模糊逻辑与应用
Game Theory\t博弈论
Geometry and Topology\t几何与拓扑
Graph Theory\t图论
History of Mathematics\t数学史
Lectures\t讲义
Logic\t逻辑学
Mathematical Foundations\t数学基础
Mathematical Physics\t数学物理
Mathematical Statistics\t数理统计
Mathematical Theory\t数学理论
Number Theory\t数论
Numerical Analysis\t数值分析
Operator Theory\t算子理论
Optimal control\t最优控制
Optimization. Operations Research\t最优化与运筹学
Probability\t概率论
Puzzle\t益智
Symmetry and group\t对称与群论
The complex variable\t复变函数
Wavelets and signal processing\t小波与信号处理
"""
"""Anatomy and physiology\t解剖学与生理学
Anesthesiology and Intensive Care\t麻醉学与重症监护
Cardiology\t心脏病学
Chinese Medicine\t中医
Clinical Medicine\t临床医学
Dentistry, Orthodontics\t牙科与正畸
Dermatology\t皮肤病学
Diabetes\t糖尿病
Diseases\t疾病
Emergency Medicine\t急诊医学
Endocrinology\t内分泌学
ENT\t耳鼻喉科
Epidemiology\t流行病学
Feng Shui\t风水
First Aid\t急救
Forensic Medicine\t法医学
Health-Related Professions\t健康相关专业
Histology\t组织学
History of Medicine\t医学史
Homeopathy\t顺势疗法
Immunology\t免疫学
Infectious diseases\t传染病
Internal Medicine\t内科学
Medicine & Nursing Reference\t医学与护理参考
Medicine & Nursing Test Prep\t医学与护理备考
Molecular Medicine\t分子医学
Natural Medicine\t自然疗法
Nephrology\t肾病学
Neurology\t神经病学
Neuroscience\t神经科学
Nursing\t护理
Obstetrics & Gynecology\t妇产科
Oncology\t肿瘤学
Ophthalmology\t眼科学
Pediatrics\t儿科学
Pharmacology\t药理学
Popular scientific literature\t科普读物
Psychiatry\t精神病学
Public Health & Medical Informatics\t公共卫生与医学信息学
Radiology\t放射学
Rehabilitation\t康复
Surgery, Orthopedics\t外科与骨科
Therapy, Psychotherapy\t治疗与心理治疗
Trial\t临床试验
Urology\t泌尿学
Veterinary Medicine\t兽医学
Yoga, Ayurveda\t瑜伽与阿育吠陀
Animal Care & Pets\t动物照护与宠物
Birds\t鸟类
Cats\t猫
Dinosaurs\t恐龙
Dogs\t狗
Exotic & Other Pets\t异宠与其他宠物
Field Guides\t野外指南
Fossils\t化石
Home Aquarium\t家庭水族
Horses\t马
Insects & Arachnids\t昆虫与蛛形纲
Mammals\t哺乳动物
Marine & Aquatic Life\t海洋与水生生物
Natural Disasters\t自然灾害
Natural History\t自然史
Natural Terrain\t自然地貌
Nature - Other\t自然其他
Pet Birds\t宠物鸟
Pet Fish\t观赏鱼
Pet Memoirs\t宠物回忆
Pet Mice, Rabbits, Hamsters, Etc.\t宠物鼠、兔、仓鼠等
Pet Pigs\t宠物猪
Pet Reptiles & Amphibians\t宠物爬宠与两栖类
Pets - General & Miscellaneous\t宠物综合
Plants & Fungi\t植物与真菌
Stargazing - Amateur's Manuals\t观星业余指南
Weather\t天气
Comedy\t喜剧
Atomic & Molecular\t原子与分子
Chaos & Dynamic Systems\t混沌与动力系统
Crystal Physics\t晶体物理
Electricity and Magnetism\t电磁学
Electrodynamics\t电动力学
General Courses\t基础课程
History of Physics\t物理学史
Light, Optics & Laser\t光学与激光
Mechanics\t力学
Mechanics: Fluid Mechanics\t力学：流体力学
Mechanics: Mechanics of deformable bodies\t力学：可变形体力学
Mechanics: Nonlinear dynamics and chaos\t力学：非线性动力学与混沌
Mechanics: Oscillations and Waves\t力学：振动与波
Mechanics: Strength of Materials\t力学：材料强度
Mechanics: Theory of Elasticity\t力学：弹性理论
Nuclear\t核物理
Optics\t光学
Physics of the Atmosphere\t大气物理
Plasma Physics\t等离子体物理
Quantum Mechanics\t量子力学
Quantum Physics\t量子物理
Relativity\t相对论
Solid State Physics\t固体物理
Spectroscopy\t光谱学
States of Matter\t物质状态
Theoretical Physics\t理论物理
Theory of Relativity and Gravitation\t相对论与引力理论
Thermodynamics\t热力学
African poetry\t非洲诗歌
American Poetry\t美国诗歌
Ancient & Classical Poetry\t古典诗歌
Arabic & Middle Eastern Poetry\t阿拉伯与中东诗歌
Asian Poetry\t亚洲诗歌
Australian, New Zealand, & Pacific Island Poetry\t澳大利亚、新西兰与太平洋诗歌
Canadian Poetry\t加拿大诗歌
English, Irish, & Scottish Poetry\t英国、爱尔兰与苏格兰诗歌
European Poetry\t欧洲诗歌
General & Miscellaneous Poetry\t诗歌综合
Indian poetry\t印度诗歌
Inspirational & Religious Poetry\t励志与宗教诗歌
Latin American & Caribbean Poetry\t拉美与加勒比诗歌
Poetics\t诗学
Poetry Anthologies\t诗歌选集
Russian Poetry\t俄罗斯诗歌
Clinical Psychology\t临床心理学
Cognitive Psychology\t认知心理学
Developmental Psychology\t发展心理学
Neuropsychology\t神经心理学
Pedagogy\t教育学
Psychoanalysis\t精神分析
Psychological Disorders\t心理障碍
Psychology - Theory, History & Research\t心理学理论、历史与研究
Psychology of Crime and Justice\t犯罪与司法心理学
Psychopathy\t病态人格
Psychotherapy\t心理治疗
Social Psychology\t社会心理学
Almanacs & Yearbooks\t年鉴与历书
Atlases & Maps\t地图册
Consumer Guides\t消费指南
Encyclopaedias\t百科全书
Genealogy & Family History\t家谱与家族史
Library & Information Science\t图书馆与信息科学
Other Reference By Subject\t其他专题参考
School Guides & Test Preparation\t学校指南与备考
Thesauri\t同义词词典
Writing\t写作
Astrology\t占星术
Atheism & Agnosticism\t无神论与不可知论
Bible\t圣经
Buddhism\t佛教
Christianity\t基督教
Esoteric, Occult, & Divination\t神秘、秘术与占卜
Hinduism\t印度教
Islam\t伊斯兰教
Jainism\t耆那教
Judaism\t犹太教
Kabbalah\t卡巴拉
Other Religions\t其他宗教
Religious Conflict\t宗教冲突
Religious Studies\t宗教学
Sacred Texts\t宗教经典
Sikhism\t锡克教
Spirituality\t灵性
Taoism & Confucianism\t道家与儒家
Theology\t神学
Theosophy & New Age\t通神论与新时代
Wicca\t威卡教
Christmas Romance\t圣诞爱情
Collections & Anthologies\t合集与选集
Contemporary Romance\t当代爱情小说
Dark Romance\t暗黑爱情
Erotic Romance\t情色爱情
Gothic Romance\t哥特爱情
Historical Romance\t历史爱情
Interracial\t跨种族
LGBTQ+ Romance\tLGBTQ+ 爱情
Military Romance\t军旅爱情
New Adult\t新成人
Other Romance Categories\t其他爱情小说分类
Paranormal Romance\t超自然爱情
Religious Romance\t宗教爱情
Romantic Comedy\t爱情喜剧
Romantic Westerns\t爱情西部
Science Fiction Romance\t科幻爱情
Sport Romance\t体育爱情
Time Travel Romance\t穿越爱情
Young Adult Romance\t青少年爱情
History of Science\t科学史
Research & Development\t研发
Science of Science\t科学学
Scientific and popular: Journalism\t科普新闻
Scientific-popular\t科普
Theories of Science\t科学理论
"""
"""Alternate Realities\t另类现实
Anthologies & Short Stories\t选集与短篇
Apocalyptic\t末世
Cyberpunk\t赛博朋克
Dystopian Fiction\t反乌托邦小说
Fantasy Fiction\t奇幻小说
High Tech & Hard Sci-Fi\t高科技与硬科幻
Military Science Fiction\t军事科幻
Other Sci-Fi\t其他科幻
Space Opera\t太空歌剧
Space Western\t太空西部
Steampunk\t蒸汽朋克
Supernatural Fiction\t超自然小说
Time Travel\t时间旅行
Urban Fiction\t都市小说
Utopian Fiction\t乌托邦小说
Addiction & Recovery\t成瘾与康复
Aging\t衰老
Alternative Medicine & Natural Healing\t替代医学与自然疗法
Beauty & Fashion\t美容与时尚
Dating\t约会
Diet & Nutrition\t饮食与营养
Digital Lifestyle\t数字生活
Divorce\t离婚
Emotional Healing\t情感疗愈
Exercise & Fitness\t运动与健身
Families & Parents\t家庭与父母
Health - Diseases & Disorders\t健康与疾病
Love & Romance\t爱情与浪漫
Marriage\t婚姻
Men's Health & Lifestyle\t男性健康与生活方式
Personal Growth & Inspiration\t个人成长与励志
Pregnancy & Childcare\t怀孕与育儿
Psychological Self-Help\t心理自助
Relationships\t人际关系
Sexuality\t性
The Art of Communication\t沟通艺术
Weddings\t婚礼
Women's Health & Lifestyle\t女性健康与生活方式
Ancient & Medieval Philosophy\t古代与中世纪哲学
Anthropology\t人类学
Asian Philosophy\t亚洲哲学
Cultural\t文化
Ethics\t伦理学
Ethnography\t民族志
European & American Philosophy\t欧美哲学
General & Miscellaneous Philosophy\t哲学综合
Geopolitics\t地缘政治
Government & Politics\t政府与政治
International Relations\t国际关系
Journalism, Media\t新闻与媒体
Major Branches of Philosophical Study\t哲学主要分支
Philosophical Positions & Movements\t哲学流派与思潮
Philosophy of Science\t科学哲学
Politics\t政治
Renaissance & Modern Philosophy\t文艺复兴与现代哲学
Social Sciences\t社会科学
Sociology\t社会学
Warfare & Defence\t战争与防务
Women's Studies\t女性研究
"""
"""Air Sports\t航空运动
Athletics & Gymnastics\t田径与体操
Ball Games\t球类运动
Bike\t自行车
Boating & Sailing\t划船与帆船
Bodybuilding\t健美
Chess\t国际象棋
Climbing & Mountaineering\t攀岩与登山
Fencing\t击剑
Football & Rugby\t足球与橄榄球
Games With Bat and Ball\t棒垒球类
Golf\t高尔夫
Hockey\t曲棍球
Hunting & Fishing\t狩猎与钓鱼
Martial Arts\t武术
Motor Sports\t赛车运动
Olympics & Olympic Sports\t奥运会与奥林匹克项目
Other Sports\t其他运动
Outdoor & Adventure Sports\t户外与探险运动
Survival\t生存技能
Training & Coaching\t训练与指导
Water Sports\t水上运动
Winter Sports\t冬季运动
Aerospace Equipment\t航空航天设备
Automation\t自动化
Communication\t通信
Construction\t建筑
Construction: Cement Industry\t建筑：水泥工业
Construction: Renovation and interior design\t建筑：装修与室内设计
Construction: Ventilation and Air Conditioning\t建筑：通风与空调
Electronics\t电子学
Electronics: Fiber Optics\t电子学：光纤
Electronics: Hardware\t电子学：硬件
Electronics: Home Electronics\t电子学：家用电器
Electronics: Microprocessor Technology\t电子学：微处理器技术
Electronics: Radio\t电子学：无线电
Electronics: Robotics\t电子学：机器人
Electronics: Signal Processing\t电子学：信号处理
Electronics: Telecommunications\t电子学：电信
Electronics: TV. Video\t电子学：电视与视频
Electronics: VLSI\t电子学：超大规模集成电路
Energy\t能源
Energy: Renewable Energy\t能源：可再生能源
Experiments, Instruments & Measurements\t实验、仪器与测量
Food Manufacturing\t食品制造
Fuel Technology\t燃料技术
Heat\t热学
Industrial Equipment and Technology\t工业设备与技术
Light Industry\t轻工业
Marine & Nautical\t海事与航海
Materials\t材料
Metallurgy\t冶金
Metrology\t计量学
Military equipment\t军事装备
Military equipment: Missiles\t军事装备：导弹
Military equipment: Weapon\t军事装备：武器
Nanotechnology\t纳米技术
Oil and Gas Technologies\t油气技术
Patent Business. Ingenuity. Innovation\t专利、创意与创新
Publishing\t出版
Refrigeration\t制冷
Regulatory Literature\t法规文献
Safety and Security\t安全与安防
Transport\t运输
Transportation: Aviation\t交通运输：航空
Transportation: Cars, Motorcycles\t交通运输：汽车与摩托
Transportation: Rail\t交通运输：铁路
Transportation: Ships\t交通运输：船舶
Water Treatment\t水处理
Africa - Travel\t非洲旅行
Asia - Travel\t亚洲旅行
Australia & Oceania - Travel\t澳大利亚与大洋洲旅行
Canadian & North American Travel\t加拿大与北美旅行
Europe - Travel\t欧洲旅行
Food, Lodging & Transportation\t餐饮、住宿与交通
Latin American & Caribbean Travel\t拉美与加勒比旅行
Middle East - Travel\t中东旅行
Pictorial\t图册
Specialty Travel\t特色旅行
Travel - Cities of the World\t世界城市
Travel - General & Miscellaneous\t旅行综合
Travel - Interests, Activities & Accommodations\t旅行兴趣、活动与住宿
Travel - Natural & Man-made Wonders of the World\t世界自然与人文奇观
Travel Essays & Descriptions\t旅行随笔与游记
Travel Photography\t旅行摄影
Travel Writing\t旅行写作
United States of America - Travel\t美国旅行
"""
)


def _build() -> dict[str, str]:
    result: dict[str, str] = {}
    for line in CATEGORY_ROWS.strip().splitlines():
        if "\t" not in line:
            continue
        en, zh = line.split("\t", 1)
        if en.strip() and zh.strip():
            result[en.strip()] = zh.strip()
    return result


CATEGORY_ZH_EXTRA = _build()
