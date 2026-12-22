# -*- coding: utf-8 -*-
"""
Generate fake WeChat SQLite databases for development/demo.
Creates MicroMsg.db (contacts) and Multi/MSG0.db (messages)
with realistic 电商私域客服 (EC private-domain customer service) conversations.

Scenario: 优蓝甄品 — 美妆个护/保健/小家电 私域店铺
客服人设: 小蓝（微信号"优蓝甄品"）

数据量（课程版 41 联系人 / 1200 消息 × 5）：
    ~200 联系人 / ~6000 消息（含 ~2% Type=34 语音，供 ASR 演示）

Usage:
    python scripts/generate_fake_data.py [output_dir]
    # Default output: ./Msg/Msg
"""
import sqlite3
import os
import sys
import random

# Output directory
OUTPUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'Msg', 'Msg')

RNG = random.Random(20261112)

# ============================================================
# Fake contacts (Chinese names, EC buyer personas)
# ============================================================
CONTACTS = [
    {"wxid": "wxid_zhangwei01", "alias": "zhangwei_life", "nickname": "张伟", "remark": "张伟-囤货党"},
    {"wxid": "wxid_lina02", "alias": "lina_mama", "nickname": "李娜", "remark": "李娜-宝妈"},
    {"wxid": "wxid_wangfang03", "alias": "wangfang88", "nickname": "王芳", "remark": "王芳-敏感肌"},
    {"wxid": "wxid_liuyang04", "alias": "liuyang_fit", "nickname": "刘洋", "remark": "刘洋-健身教练"},
    {"wxid": "wxid_chenxi05", "alias": "chenxi_ing", "nickname": "陈曦", "remark": "陈曦-成分党"},
    {"wxid": "wxid_zhaolei06", "alias": "zhaolei_fin", "nickname": "赵磊", "remark": "赵磊-送礼盒"},
    {"wxid": "wxid_sunli07", "alias": "sunli_hr", "nickname": "孙丽", "remark": "孙丽-公司团购"},
    {"wxid": "wxid_zhoujie08", "alias": "zhoujie_stu", "nickname": "周杰", "remark": "周杰-学生党"},
    {"wxid": "wxid_wumin09", "alias": "wumin_teach", "nickname": "吴敏", "remark": "吴敏-教师"},
    {"wxid": "wxid_huanghai10", "alias": "huanghai_sale", "nickname": "黄海", "remark": "黄海-代购同行"},
    {"wxid": "wxid_tangyan11", "alias": "tangyan_nurse", "nickname": "唐燕", "remark": "唐燕-护士"},
    {"wxid": "wxid_hejun12", "alias": "hejun_arch", "nickname": "何军", "remark": "何军-给媳妇买"},
    {"wxid": "wxid_guofei13", "alias": "guofei_media", "nickname": "郭飞", "remark": "郭飞-带货博主"},
    {"wxid": "wxid_xulei14", "alias": "xulei_driver", "nickname": "徐磊", "remark": "徐磊-跑运输"},
    {"wxid": "wxid_malin15", "alias": "malin_acct", "nickname": "马琳", "remark": "马琳-会计报销"},
    {"wxid": "wxid_songwei16", "alias": "songwei_grad", "nickname": "宋伟", "remark": "宋伟-研究生"},
    {"wxid": "wxid_dengxia17", "alias": "dengxia_shop", "nickname": "邓霞", "remark": "邓霞-美容院老板"},
    {"wxid": "wxid_caojie18", "alias": "caojie_mech", "nickname": "曹杰", "remark": "曹杰-机械工程师"},
    {"wxid": "wxid_fengli19", "alias": "fengli_art", "nickname": "冯丽", "remark": "冯丽-美术老师"},
    {"wxid": "wxid_panyu20", "alias": "panyu_law", "nickname": "潘宇", "remark": "潘宇-律师"},
    {"wxid": "wxid_yeling21", "alias": "yeling_food", "nickname": "叶玲", "remark": "叶玲-餐饮老板"},
    # ---- 电商场景扩充 ----
    {"wxid": "wxid_xushuang22", "alias": "xushuang_ops", "nickname": "徐爽", "remark": "徐爽-跨境迷"},
    {"wxid": "wxid_longfei23", "alias": "longfei_gis", "nickname": "龙飞", "remark": "龙飞-户外党"},
    {"wxid": "wxid_wuqian24", "alias": "wuqian_doc", "nickname": "吴倩", "remark": "吴倩-熬夜文案"},
    {"wxid": "wxid_zhenghao25", "alias": "zhenghao_auto", "nickname": "郑豪", "remark": "郑豪-程序员"},
    {"wxid": "wxid_huixin26", "alias": "huixin_bank", "nickname": "回鑫", "remark": "回鑫-银行柜员"},
    {"wxid": "wxid_zhaoxin27", "alias": "zhaoxin_test", "nickname": "赵欣", "remark": "赵欣-测试工程师"},
    {"wxid": "wxid_machao28", "alias": "machao_log", "nickname": "马超", "remark": "马超-物流经理"},
    {"wxid": "wxid_lanying29", "alias": "lanying_pharm", "nickname": "兰英", "remark": "兰英-药剂师"},
    {"wxid": "wxid_tianyu30", "alias": "tianyu_game", "nickname": "田宇", "remark": "田宇-游戏策划"},
    {"wxid": "wxid_baihe31", "alias": "baihe_fit", "nickname": "白荷", "remark": "白荷-瑜伽老师"},
    {"wxid": "wxid_shijin32", "alias": "shijin_fin", "nickname": "石进", "remark": "石进-审计"},
    {"wxid": "wxid_dongmin33", "alias": "dongmin_edu", "nickname": "董敏", "remark": "董敏-孕中期"},
    {"wxid": "wxid_qiubo34", "alias": "qiubo_media", "nickname": "邱波", "remark": "邱波-视频剪辑"},
    {"wxid": "wxid_hanyue35", "alias": "hanyue_realest", "nickname": "韩月", "remark": "韩月-房产中介"},
    {"wxid": "wxid_yanfeng36", "alias": "yanfeng_pilot", "nickname": "严峰", "remark": "严峰-机务维修"},
    {"wxid": "wxid_songjia37", "alias": "songjia_nurse", "nickname": "宋佳", "remark": "宋佳-ICU护士"},
    {"wxid": "wxid_tangtang38", "alias": "tangtang_kid", "nickname": "唐棠", "remark": "唐棠-大二在读"},
    {"wxid": "wxid_luwu39", "alias": "luwu_farmer", "nickname": "陆吾", "remark": "陆吾-新农人"},
    {"wxid": "wxid_xiaoyu40", "alias": "xiaoyu_psych", "nickname": "萧雨", "remark": "萧雨-心理咨询师"},
    {"wxid": "wxid_weiran41", "alias": "weiran_car", "nickname": "魏然", "remark": "魏然-汽修"},
]

# 程序化补足到 ~200 个联系人（固定种子，可复现）
_SURNAMES = ["周", "吴", "郑", "王", "冯", "陈", "蒋", "沈", "韩", "杨", "朱", "秦", "许", "何", "吕",
             "施", "张", "孔", "曹", "严", "华", "金", "魏", "陶", "姜", "戚", "谢", "邹", "潘", "葛"]
_GIVEN = ["小雨", "晓东", "嘉怡", "一诺", "梓涵", "浩然", "欣怡", "泽宇", "若彤", "明轩",
          "静雅", "书瑶", "彦文", "乐琪", "铭远", "千雅", "可昕", "亦辰", "思睿", "沐白"]
_BUYER_TAGS = ["复购老客", "价格敏感", "囤货党", "成分党", "送礼需求", "跨境爱好者", "敏感肌",
               "宝妈", "学生党", "直邮党", "团购联系人", "企业采购", "换季采购", "试用装用户",
               "会员日活跃", "晒单达人", "售后疑难户", "新客首单", "老带新推荐", "节前采购"]


def _build_contacts(target=200):
    contacts = list(CONTACTS)
    idx = len(contacts) + 1
    while len(contacts) < target:
        name = RNG.choice(_SURNAMES) + RNG.choice(_GIVEN)
        tag = RNG.choice(_BUYER_TAGS)
        wxid = f"wxid_ec{idx:04d}"
        contacts.append({
            "wxid": wxid,
            "alias": f"buyer_{wxid[6:]}",
            "nickname": name,
            "remark": f"{name}-{tag}",
        })
        idx += 1
    return contacts


ALL_CONTACTS = _build_contacts(200)

# ============================================================
# EC conversations — (is_sender, content)
# is_sender=True 为店铺客服（小蓝），False 为客户
# ============================================================
CONVERSATIONS = [
    # --- 初次咨询：面霜成分 ---
    [
        (False, "你好 在抖音刷到你们家\n想问下那个修护面霜"),
        (True, "在的\n你说的是玻色因那款吗"),
        (False, "对 我是敏感肌\n之前用别家烂过脸 有点怕"),
        (True, "理解 那款无酒精无香精\n敏感肌能用的"),
        (False, "真假的 有检测报告吗"),
        (True, "有 药监备案齐全\n我把报告截图发你"),
        (False, "行 那多少钱"),
        (True, "平台价格经常有活动\n你把想拍的款先发我\n我帮你领可用的券和赠品"),
    ],
    # --- 议价：比价别家 ---
    [
        (False, "别家同款才卖一半价\n你们怎么这么贵"),
        (True, "你把那边链接发我看看\n大概率浓度不一样"),
        (False, "[链接]就这个"),
        (True, "他家是低浓度的\n我们烟酰胺纯度高一档"),
        (False, "那能便宜点不"),
        (True, "价格我做不了主\n现在有两张券能叠 我发你"),
        (False, "就这啊"),
        (True, "再送你个小样\n不合适七天能退 零风险"),
    ],
    # --- 尺码咨询 ---
    [
        (False, "那条连衣裙\n我165 52公斤穿多大"),
        (True, "M够了\n这条版型偏大"),
        (False, "我上次网购买大了\n退了好麻烦"),
        (True, "拿不准就报身材我帮你选\n真不合适 吊牌别拆 七天随便退"),
        (False, "好的 米白还有货吗"),
        (True, "有现货\n48小时内发"),
    ],
    # --- 催发货 ---
    [
        (False, "我前天下的单\n咋还没发货"),
        (True, "别急\n订单号发我查下"),
        (False, "6823XXXX91"),
        (True, "看到了 在仓库排单\n明天肯定出"),
        (False, "急用 明天发不出算了"),
        (True, "放心 发不出我主动跟你说\n出了单号第一时间发你"),
    ],
    # --- 物流异常 ---
    [
        (False, "快递三天没动了\n是不是丢了"),
        (True, "单号给我\n我去催网点"),
        (False, "SF1356XXXX"),
        (True, "查了 卡在转运中心\n件在 没丢"),
        (False, "那啥时候能到"),
        (True, "明晚前不动\n直接给你补发 不用你等退回"),
    ],
    # --- 改地址 ---
    [
        (False, "地址填错了\n能改吗 还没发货吧"),
        (True, "还没发\n新地址直接发我"),
        (False, "山东省青岛市崂山区XX路12号 李娜收 139XXXX00"),
        (True, "改好了\n我备注了发货前再核对一遍"),
        (False, "效率可以"),
        (True, "应该的"),
    ],
    # --- 破损补发 ---
    [
        (False, "拆开快递瓶子是裂的[裂开]"),
        (True, "拍两张照片给我\n裂口和外盒都拍"),
        (False, "[图片][图片]"),
        (True, "收到了 是我们的问题\n新的今天补发 顺丰"),
        (False, "这瓶要退回去吗"),
        (True, "不用退\n拍个销毁照就行 留着也没用"),
    ],
    # --- 发错货 ---
    [
        (False, "发错了啊\n我要的是米白 发来是黑色"),
        (True, "核对过了 是拣货错\n黑色你留着 一起换"),
        (False, "咋退"),
        (True, "我提了换货单\n快递员上门取 不收你钱"),
        (False, "那米白几天到"),
        (True, "今天取走 明天就发"),
    ],
    # --- 维修 ---
    [
        (False, "那个美容仪充不进电了\n才买俩月"),
        (True, "先换个插座试试\n充的是指示灯亮不"),
        (False, "灯都不亮"),
        (True, "那就是线的问题\n保修期内 寄厂家换新"),
        (False, "要寄整个机器吗"),
        (True, "只寄主机\n地址我发你 运费我们到付"),
    ],
    # --- 七天无理由 ---
    [
        (False, "口红试色不喜欢\n没拆封能退吗"),
        (True, "塑封没拆就能退\n走七天无理由"),
        (False, "退款几天到账"),
        (True, "仓库签收后质检\n退款原路退回 一般三天"),
        (False, "行 我提交了"),
        (True, "看到单子了\n我盯着 到件就给你提"),
    ],
    # --- 退款挽留 ---
    [
        (False, "昨晚脑子一热下的单\n帮我退了吧"),
        (True, "是不想要了还是买错了"),
        (False, "就想退 感觉用不上"),
        (True, "还没发货 能全额退\n这个色号其实百搭 要不再留两天"),
        (False, "不用了 退吧"),
        (True, "行 不为难你\n现在给你取消 原路退回"),
    ],
    # --- 退款进度 ---
    [
        (False, "退的货都到了\n钱咋还没退我"),
        (True, "我查下\n是套装里那件面霜吗"),
        (False, "对 就面霜"),
        (True, "质检今天过了\n退款已提交 原路退回"),
        (False, "好 那我再等等"),
        (True, "最迟明天到账\n没到再来找我"),
    ],
    # --- 跨境实名 ---
    [
        (False, "买个体霜还要身份证？\n安全吗"),
        (True, "跨境件海关要求实名\n信息只走清关"),
        (False, "那要正反面？"),
        (True, "只传正面\n水印随便打上"),
        (False, "行吧 多久能到"),
        (True, "清关一般5到15天\n卡了我随时同步你"),
    ],
    # --- 关税 ---
    [
        (False, "这个会被税吗\n税谁出"),
        (True, "页面是含税价\n不用再掏"),
        (False, "那为啥有人收到要补税"),
        (True, "抽查身份那类是信息没对上\n按短信提示回就行"),
        (False, "懂了"),
        (True, "放心拍\n卡关我来盯"),
    ],
    # --- 清关慢 ---
    [
        (False, "显示清关中\n都一个礼拜了还没动"),
        (True, "这几天口岸量大\n我让清关组加急看下"),
        (False, "别是丢关了吧"),
        (True, "不会 状态在就行\n最晚后天给你更新"),
        (False, "好 我等到后天"),
        (True, "有问题我提前跟你说\n不会让你干等"),
    ],
    # --- 好评返积分 ---
    [
        (False, "东西收到了 挺好用的"),
        (True, "用着顺手就好\n方便的话晒个带图评价"),
        (False, "返积分是吧"),
        (True, "对 15字以上就返\n下次下单直接抵"),
        (False, "发哪"),
        (True, "订单页面直接传\n评完截图给我"),
    ],
    # --- 差评挽回 ---
    [
        (False, "反正就那样吧\n差评我已经发了"),
        (True, "先不说评的事\n是哪一步不好用"),
        (False, "泵头按半天出不来"),
        (True, "这是头一次压空了\n多按十下就出 不行直接给你换"),
        (False, "那我再试试"),
        (True, "试完不行喊我\n换货今天就能安排"),
    ],
    # --- 会员复购 ---
    [
        (False, "上次买的用完了\n再买有优惠吗"),
        (True, "你今年三单了\n已经到银卡门槛"),
        (False, "银卡有啥"),
        (True, "常年95折\n生日还发券"),
        (False, "那直接给我链接"),
        (True, "发你 记得登账号\n折扣自动带上"),
    ],
    # --- 耗材提醒 ---
    [
        (False, "你提醒我换滤芯的\n我家那台用哪种"),
        (True, "你去年买的是S3那台\n配2号滤芯"),
        (False, "别家的能通用吗"),
        (True, "接口一样但过滤等级低\n建议原装"),
        (False, "行 来两个"),
        (True, "老客券给你挂上了\n拍两盒那档最划算"),
    ],
    # --- 发票 ---
    [
        (False, "能开发票吗\n要公司抬头的"),
        (True, "能开 电子普票\n专票也行"),
        (False, "专票要啥"),
        (True, "抬头 税号 开户行\n一套发我"),
        (False, "多久能开出来"),
        (True, "三个工作日\n开好短信发你"),
    ],
    # --- 下单流程（中老年） ---
    [
        (False, "我看了半天\n这个咋买啊"),
        (True, "我直接发你链接\n点开就能拍"),
        (False, "拍了 然后呢"),
        (True, "选微信支付\n收货地址写家里的"),
        (False, "成了"),
        (True, "好 发货了跟你说"),
    ],
    # --- 保存知识 ---
    [
        (False, "精华开封后能放多久\n我囤了三瓶"),
        (True, "开封后别超六个月\n三瓶有点多了"),
        (False, "我看便宜就没忍住[捂脸]"),
        (True, "便宜也别囤太多\n活性放了就掉"),
        (False, "要放冰箱吗"),
        (True, "不用 阴凉避光\n别放浴室"),
    ],
    # --- 成分科普 ---
    [
        (False, "烟酰胺到底白不白\n还是噱头"),
        (True, "有用\n它拦的是黑色素往上走"),
        (False, "那为啥我用没效果"),
        (True, "浓度不够或者时间不够\n至少坚持八周"),
        (False, "白天能用吗"),
        (True, "能 但防晒得跟上\n不然白搭"),
    ],
    # --- 缺货到货 ---
    [
        (False, "那个色号啥时候补货\n之前没抢到"),
        (True, "月底到一批\n我记你名字 到货先跟你说"),
        (False, "别又是秒没"),
        (True, "到货我先私聊你\n你当天拍就稳"),
        (False, "好"),
        (True, "到了通知你\n不急这两天"),
    ],
    # --- 送礼 ---
    [
        (False, "想给我妈买套护肤品\n她五十多"),
        (True, "阿姨皮肤干不干\n有没有用惯的牌子"),
        (False, "干 之前随便买的都一般"),
        (True, "那走滋养那套\n抗老修护都有"),
        (False, "有礼盒装吗"),
        (True, "有 带手提袋\n要不要卡片 我让仓库放"),
    ],
    # --- 团购 ---
    [
        (False, "我们公司想订50份年会礼品\n有团购价吗"),
        (True, "50份够团购档了\n你们预算大概什么区间"),
        (False, "一份一百出头"),
        (True, "那选洗护那套礼盒正合适\n我出一份报价单 含发票"),
        (False, "发货能统一到日子吗"),
        (True, "可以 提前三天\n我排专线"),
    ],
    # --- 奶粉适配 ---
    [
        (False, "想给我妈买奶粉\n她喝牛奶拉肚子"),
        (True, "阿姨多大年纪\n是乳糖不耐还是血糖有顾虑"),
        (False, "72 血糖有点高"),
        (True, "那选无蔗糖那款\n乳糖也水解过"),
        (False, "能冲稀点喝吗"),
        (True, "按说明冲就行\n别自己调浓度"),
    ],
    # --- 两款对比 ---
    [
        (False, "烟酰胺那款和玻色因那款哪个好"),
        (True, "看你要啥\n提色走烟酰胺 修护走玻色因"),
        (False, "我又有暗陈又想修护"),
        (True, "那就晚上玻色因\n白天烟酰胺加防晒"),
        (False, "两套都买划算吗"),
        (True, "平台价格经常有活动\n你把想拍的款先发我\n我帮你领可用的券和赠品"),
    ],
    # --- 使用顺序 ---
    [
        (False, "水乳精华面霜\n到底什么顺序用"),
        (True, "洁面完 水 精华 乳\n最后面霜锁住"),
        (False, "面霜和乳不是重复吗"),
        (True, "干皮两个都要\n油皮到乳就停"),
        (False, "我混油 那冬天咋办"),
        (True, "冬天两颊加面霜\nT区照旧"),
    ],
    # --- 孕妇咨询 ---
    [
        (False, "孕妇能用你们家精华吗"),
        (True, "哪一款\n我查下成分"),
        (False, "就淡纹那个油"),
        (True, "那款有视黄醇\n孕期不建议"),
        (False, "那有啥能用的"),
        (True, "基础保湿那套都能用\n成分表我发你 产检时也可以给医生看"),
    ],
    # --- 直播间来的 ---
    [
        (False, "刚看你们直播\n那个套餐还有吗"),
        (True, "直播间的库存下播就锁了\n店铺链接里还有最后几组"),
        (False, "价格和直播一样吗"),
        (True, "平台价格经常有活动\n你把想拍的款先发我\n我帮你领可用的券和赠品"),
        (False, "那你给我个链接"),
        (True, "发你了\n券记得先领再拍 顺序反了用不上"),
    ],
    # --- 补差价争议 ---
    [
        (False, "我刚买完就降价了\n退我差价"),
        (True, "你发下订单号\n我看有没有价保"),
        (False, "6823XXXX77"),
        (True, "这个在15天价保里\n差价我提给财务"),
        (False, "几天退下来"),
        (True, "两三个工作日\n原路退回"),
    ],
    # --- 快递指定 ---
    [
        (False, "能不能发顺丰\n中通到我们镇上不派件"),
        (True, "我看下合作快递\n你地址是哪个镇"),
        (False, "甘肃白银某某镇"),
        (True, "那走顺丰\n补个差价就行"),
        (False, "差多少"),
        (True, "页面下单有顺丰选项\n勾上自动算"),
    ],
    # --- 显示签收没收到 ---
    [
        (False, "显示签收了\n我根本没收到啊"),
        (True, "先看一眼物业或驿站\n经常是代收了"),
        (False, "都没有"),
        (True, "那我让网点24小时内找件\n找不到直接补发"),
        (False, "好 你们得盯紧点"),
        (True, "应该的\n有结果我主动说"),
    ],
    # --- 售后回访 ---
    [
        (False, "你们上周打回访电话那位？"),
        (True, "对 是我\n面霜用着还适应吗"),
        (False, "还行 就是有点搓泥"),
        (True, "等吸收两分钟再下面霜\n用量减半试试"),
        (False, "好 我改改"),
        (True, "一周后还不行找我\n给你换清爽那款"),
    ],
]

# ============================================================
# Filler single/paired messages
# ============================================================
FILLER_MESSAGES = [
    (False, "收到 谢谢"),
    (True, "客气 有问题随时喊我"),
    (False, "在吗"),
    (True, "在 说"),
    (False, "今天上新吗"),
    (True, "晚上八点\n链接群里发"),
    (False, "[OK]"),
    (True, "好 那就先这样"),
    (False, "发什么快递"),
    (True, "默认中通\n备注能换顺丰"),
    (False, "几点发货截单"),
    (True, "下午四点前拍下当天走"),
    (False, "好的我周末看看"),
    (True, "行 想好了直接拍"),
    (False, "这个有保质期吗"),
    (True, "有 日期都新鲜\n发货前给你拍"),
    (False, "麻烦快点 着急用"),
    (True, "催过了 明天出单号"),
    (True, "上次拍的那单签收了\n用着有问题随时找我"),
    (False, "挺好 用完再来"),
    (True, "老客有专属券\n下次来找我领"),
]

# 语音消息（Type=34）内容占位；ASR 演示用 mock 转写
VOICE_PLACEHOLDER = '<msg><voicemsg endflag="1" length="{ms}" voicelength="{sec}" voiceformat="4" /></msg>'


def create_micromsg_db(output_dir: str):
    """Create MicroMsg.db with fake contacts."""
    db_path = os.path.join(output_dir, "MicroMsg.db")
    os.makedirs(output_dir, exist_ok=True)

    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE Contact (
            UserName TEXT,
            Alias TEXT,
            NickName TEXT,
            Remark TEXT,
            SmallHeadImgUrl TEXT
        )
    """)

    for c in ALL_CONTACTS:
        conn.execute(
            "INSERT INTO Contact (UserName, Alias, NickName, Remark, SmallHeadImgUrl) VALUES (?, ?, ?, ?, ?)",
            (c["wxid"], c["alias"], c["nickname"], c["remark"], None),
        )

    conn.commit()
    conn.close()
    print(f"[OK] Created {db_path} with {len(ALL_CONTACTS)} contacts")


def _insert_msg(conn, msg_id, talker, content, ts, msg_type, is_sender, svr_id, display=None):
    conn.execute(
        "INSERT INTO MSG (localId, StrTalker, StrContent, CreateTime, Type, SubType, IsSender, DisplayContent, BytesExtra, MsgSvrID) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (msg_id, talker, content, ts, msg_type, 0, int(is_sender), display, None, svr_id),
    )
    return msg_id + 1, svr_id + 1


def create_msg_db(output_dir: str, total_messages: int = 6000):
    """Create Multi/MSG0.db with fake EC messages (~2% voice, Type=34)."""
    multi_dir = os.path.join(output_dir, "Multi")
    os.makedirs(multi_dir, exist_ok=True)
    db_path = os.path.join(multi_dir, "MSG0.db")

    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE MSG (
            localId INTEGER PRIMARY KEY,
            StrTalker TEXT,
            StrContent TEXT,
            CreateTime INTEGER,
            Type INTEGER,
            SubType INTEGER,
            IsSender INTEGER,
            DisplayContent TEXT,
            BytesExtra BLOB,
            MsgSvrID INTEGER
        )
    """)

    # Base timestamp: 2026-04-01 09:00:00 CST
    # day_offset(0~182) + time_offset(0~12h) → 2026-04-01 ~ 2026-09-30 区间
    base_ts = 1775005200
    msg_id = 1
    svr_id = 9000000000000000000

    messages_generated = 0

    # First pass: every contact gets at least one conversation
    for contact in ALL_CONTACTS:
        if messages_generated >= total_messages:
            break
        session_id = contact["wxid"]
        conversation = RNG.choice(CONVERSATIONS)
        day_offset = RNG.randint(0, 182) * 86400
        time_offset = RNG.randint(0, 43200)

        for i, (is_sender, content) in enumerate(conversation):
            if messages_generated >= total_messages:
                break
            ts = base_ts + day_offset + time_offset + i * RNG.randint(30, 180)
            # 每段对话随机让一条客户长消息变成语音(约1/12概率)
            if not is_sender and RNG.random() < 0.08:
                sec = RNG.randint(3, 12)
                msg_id, svr_id = _insert_msg(
                    conn, msg_id, session_id, VOICE_PLACEHOLDER.format(ms=sec * 1000, sec=sec),
                    ts, 34, is_sender, svr_id, display=f"[语音] {sec}''")
            else:
                msg_id, svr_id = _insert_msg(conn, msg_id, session_id, content, ts, 1, is_sender, svr_id)
            messages_generated += 1

    # Second pass: random conversations until target
    while messages_generated < total_messages:
        contact = RNG.choice(ALL_CONTACTS)
        session_id = contact["wxid"]
        conversation = RNG.choice(CONVERSATIONS)
        day_offset = RNG.randint(0, 182) * 86400
        time_offset = RNG.randint(0, 43200)

        for i, (is_sender, content) in enumerate(conversation):
            if messages_generated >= total_messages:
                break
            ts = base_ts + day_offset + time_offset + i * RNG.randint(30, 180)
            if not is_sender and RNG.random() < 0.08:
                sec = RNG.randint(3, 12)
                msg_id, svr_id = _insert_msg(
                    conn, msg_id, session_id, VOICE_PLACEHOLDER.format(ms=sec * 1000, sec=sec),
                    ts, 34, is_sender, svr_id, display=f"[语音] {sec}''")
            else:
                msg_id, svr_id = _insert_msg(conn, msg_id, session_id, content, ts, 1, is_sender, svr_id)
            messages_generated += 1

    # Remaining: filler
    while messages_generated < total_messages:
        contact = RNG.choice(ALL_CONTACTS)
        is_sender, content = RNG.choice(FILLER_MESSAGES)
        day_offset = RNG.randint(0, 182) * 86400
        ts = base_ts + day_offset + RNG.randint(0, 43200)
        msg_id, svr_id = _insert_msg(conn, msg_id, contact["wxid"], content, ts, 1, is_sender, svr_id)
        messages_generated += 1

    conn.commit()
    # 统计语音条数
    cur = conn.execute("SELECT COUNT(*) FROM MSG WHERE Type=34")
    voice_count = cur.fetchone()[0]
    conn.close()
    print(f"[OK] Created {db_path} with {messages_generated} messages ({voice_count} voice)")


def main():
    output_dir = os.path.abspath(OUTPUT_DIR)
    print(f"Generating fake WeChat data in: {output_dir}")
    print("=" * 50)

    create_micromsg_db(output_dir)
    create_msg_db(output_dir, total_messages=6000)

    # Create empty MSG1-5.db
    multi_dir = os.path.join(output_dir, "Multi")
    for i in range(1, 6):
        db_path = os.path.join(multi_dir, f"MSG{i}.db")
        if not os.path.exists(db_path):
            conn = sqlite3.connect(db_path)
            conn.execute("""
                CREATE TABLE MSG (
                    localId INTEGER PRIMARY KEY,
                    StrTalker TEXT,
                    StrContent TEXT,
                    CreateTime INTEGER,
                    Type INTEGER,
                    SubType INTEGER,
                    IsSender INTEGER,
                    DisplayContent TEXT,
                    BytesExtra BLOB,
                    MsgSvrID INTEGER
                )
            """)
            conn.commit()
            conn.close()

    print("=" * 50)
    print("[DONE] Fake data ready. Run ETL:")
    print("  POST http://localhost:8000/api/admin/etl?clear_existing=true")


if __name__ == "__main__":
    main()
