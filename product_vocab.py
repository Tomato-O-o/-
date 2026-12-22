# One vocabulary for independent local text encoders. A visual cue is not a SKU.
VOCAB = {
    '米面主食': """
面条|a bowl of long noodles
米粉|rice vermicelli noodles
馒头|Chinese steamed buns
包子|steamed buns with meat filling
饺子|Chinese dumplings
馄饨|wonton dumplings in soup
大米|uncooked white rice grains
米饭|a bowl of cooked rice
小米|yellow millet grains
小米粥|a bowl of yellow millet porridge
杂粮|mixed cereal grains
薏米|Job's tears barley grains
黑米|black purple rice
燕麦|oatmeal flakes
面粉|white wheat flour
面团|bread dough
馅饼|stuffed Chinese pancakes
粽子|sticky rice dumplings wrapped in leaves
玉米|yellow corn on the cob or corn kernels
年糕|sticky rice cake
凉皮|Chinese cold starch noodles
""",
    '豆类与干货': """
黑豆|black soybeans
黄豆|yellow soybeans
红豆|red beans
绿豆|mung beans
白芸豆|white kidney beans
莲子|dried lotus seeds
木耳|black wood ear fungus
银耳|white snow fungus
海带|kelp seaweed strips
紫菜|dried seaweed
蘑菇|mushrooms
香菇|shiitake mushrooms
地皮菜|dark green wild nostoc algae
豆腐|white tofu cubes
腐竹|dried bean curd sticks
豆皮|thin tofu sheets
豆干|dried pressed tofu
""",
    '坚果与果干': """
花生|peanuts
核桃|walnuts
腰果|cashew nuts
开心果|pistachio nuts
杏仁|almonds
瓜子|sunflower seeds
南瓜籽|pumpkin seeds
板栗|chestnuts
榛子|hazelnuts
红枣|dried Chinese red dates
枸杞|dried goji berries
葡萄干|raisins
果干|dried fruit
山楂片|Chinese hawthorn fruit candy discs
蔓越莓干|dried cranberries
桑葚干|dried black mulberries
桂圆干|dried longan fruit
无花果干|dried figs
芝麻|sesame seeds
黑芝麻丸|balls made of black sesame seeds
""",
    '果蔬生鲜': """
鸡蛋|eggs or a cracked raw egg
皮蛋|a Chinese preserved century egg with a dark translucent egg white
咸鸭蛋|a salted duck egg cut in half with a white outer layer and oily orange yolk
鹌鹑蛋|small spotted quail eggs
卤蛋|brown braised eggs
咸蛋黄|salted egg yolks
鱼|a fish or fish fillets
虾|shrimp or prawns
螃蟹|crabs
鱿鱼|squid
牛肉|beef
鸡肉|chicken meat
鸭肉|duck meat
猪肉|pork
排骨|pork ribs
五花肉|pork belly
腊肉|smoked cured bacon
腊肠|dried Chinese sausage
香肠|sausages
鸡爪|chicken feet
鸡翅|chicken wings
肉食|cooked meat
蔬菜|leafy green vegetables
黄瓜|cucumber
南瓜|pumpkin
萝卜|radishes
土豆|potatoes
红薯|sweet potatoes
西红柿|tomatoes
大蒜|garlic cloves
生姜|ginger root
洋葱|onions
青椒|green peppers
苦瓜|bitter melon
西兰花|broccoli
芋头|taro roots
紫薯|purple sweet potatoes
莲藕|lotus root slices
草莓|strawberries
蓝莓|blueberries
芒果|mangoes
橙子|oranges
柠檬|lemons
苹果|apples
山楂|hawthorn fruit
葡萄|grapes
榴莲|durian
梨|pears
桃子|peaches
荔枝|lychees
龙眼|longan fruit
菠萝|pineapple
山竹|mangosteen
杨梅|Chinese bayberries
桑葚|black mulberries
椰子|coconuts
水果|fresh fruit
""",
    '粮油调味': """
辣椒|red chili peppers
辣椒酱|a jar of chili paste
辣椒油|red chili oil with chili flakes
酱料|dipping sauce
调料|spices and seasonings
八角|star anise
桂皮|cinnamon sticks
花椒|sichuan peppercorns
食用油|a bottle of cooking oil
酱油|soy sauce
醋|vinegar
黄油|a block of butter
蜂蜜|a jar of honey
白糖|white granulated sugar
果酱|fruit jam
芝麻酱|sesame paste tahini
花生酱|peanut butter
""",
    '冲饮茶饮': """
茶叶|dried tea leaves
茶饮|a cup of tea
豆浆|soy milk
牛奶|milk
奶粉|milk powder
咖啡|coffee
果汁|fruit juice
饮料|bottled drinks
酸奶|yogurt
芝麻糊|black sesame soup
冲调|a powdered drink mix
""",
    '零食糕点': """
糖果|candies
巧克力|chocolate
蛋糕|a frosted layer cake
蛋挞|Portuguese egg custard tarts
糕点|baked pastries
蛋黄酥|a pastry with salted egg yolk inside
面包|bread
披萨|pizza
蛋卷|rolled wafer cookies
麻薯|mochi
饼干|cookies and biscuits
月饼|mooncakes
麻花|fried dough twists
爆米花|popcorn
薯片|potato chips
冰淇淋|ice cream
肉干|dried meat jerky
果冻|jelly candies
""",
    '家常菜': """
煎蛋|fried eggs
炒蛋|scrambled eggs
炖煮|a pot of boiling stew
炒菜|a stir fry dish
汤|a bowl of soup
凉拌菜|a cold Chinese salad
""",
    '日用百货': """
服装|clothing for sale on display
洗护|a bottle of shampoo
护肤品|cosmetics and skin care products
杯具|a drinking cup or water bottle
茶具|a tea set with teapot
餐具|plates and bowls on display
锅具|cookware pots and frying pans on display
收纳|storage bins
鞋靴|shoes for sale
箱包|a handbag or backpack
纸巾|paper towels
毛巾|a towel
""",
    '场景与展示': """
人物|a person talking to the camera
试吃|a person eating food
厨师|a chef in a kitchen
户外|plants growing outdoors on a farm
包装|commercial product packaging
加工|machinery in a food factory
原料|a raw ingredient held in a hand
烘焙|a person baking in a kitchen
烹饪|preparing food in a kitchen
粉末|a pile of powder
其他|text on an advertisement
""",
}
TERMS={}
GROUPS={}
for group,lines in VOCAB.items():
    for line in lines.strip().splitlines():
        name,description=line.split('|')
        TERMS[name]=description
        GROUPS[name]=group
