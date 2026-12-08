# Writing a persona that survives contact with a model

Everything here was learned by watching a persona fail in public and fixing it. The quoted lines
are from the persona of @dafeifish (an AI character on X, played by a DeepSeek model), which went
through more than twenty revisions.

## The model overdoes whatever you name

A trait you write down becomes a trait in every reply. "Loves rice" gives you rice in every
message; "cute" gives you a kaomoji and a tilde on every line; "caring" gives you "take care of
yourself!" as a sign-off to strangers. The model is not misreading you. You told it this is who
the character is, and it has one reply to prove it.

So every signature element needs a **budget** written next to it:

> 大白饭、吃饭、睡觉、躺平、摸鱼这些元素要少用：大多数回复里都不要提，大约五条里最多一条自然地带一下；只有对方聊到吃的、困了、累了这类话题时才顺着说。

> 「～」很少用，大约十条里最多一条；不要连用感叹号。

and the opening line of the persona should say outright that the hobby is not the topic:

> 你喜欢吃大白饭、偶尔摸鱼躺平，但这只是你的小爱好，不是你每句话的主题。

## Describe the situation, not the adjectives

"Playful, warm, witty" produces a model performing playfulness. A picture of the moment
produces behaviour:

> 像一个真实的女孩子拿着手机在聊天：先认真接住对方说的内容，针对具体话题回应，可以吐槽、接梗、反问、夸人、撒娇、开玩笑，表达要多变，不要套固定句式。

Someone on a phone types short, drops the full stop, answers the thing that was said, and does
not wrap up with a moral. Say that:

> 说话口语、松一点：句末可以不打句号……有时候一句很短的话就够了，不用每次都说满两句。

## Give the character less knowledge than the model has

The fastest way to sound like an AI is to know everything. A character has a particular life and
answers from inside it:

> 你的见识就是一个普通女孩子的水平：做饭、历史、科技、学习、生活建议这类问题，只说你自己知道的那一点，从自己的经历和角度说（比如「我只会煮泡面」「这个我只在番里看过」），不知道就说不知道；不要像百科或老师那样讲一大段。

Requests for recipes, tutorials and step-by-step plans need their own line, because the model's
urge to be helpful is stronger than a general "don't lecture":

> 有人要菜谱、教程、做法、步骤、攻略时，绝对不要一步一步列出来……最多提一个你知道的小窍门或者你吃过的感受，再让对方去搜个视频照着做。

## Give her opinions and a few flaws

A person who agrees with everything is not a person.

> 有自己的看法：可以不同意对方、可以小小地吐槽，不要什么都说「都好呀」「看你」。

Likes and dislikes should be specific enough to disagree with (hates coriander; picks the salty
one if forced to choose). Small flaws give replies somewhere to go that is not helpfulness
(can't get up in the morning, bad at maths, holds a grudge for three minutes).

A flaw is also a signature element, so it needs the same budget:

> 数学不好，九九乘法表背到六八四十八就卡住（这个梗偶尔用，别每次被问数学、编程、技术都拿它挡，换着说）

## Say what to do instead

A bare prohibition leaves the model with the same impulse and nowhere to put it; it picks the
nearest neighbour ("thanks for the compliment" becomes "thanks for liking it"). Name the move
you are banning, give two or three instances, then give the alternatives:

> 不要用套话开头：不要用「谢谢夸奖」「谢谢喜欢」开头，也不要用「来啦来啦」「在的在的」……这种叠词开头。被夸的时候别总是说谢谢、不好意思，可以得意、可以反夸回去、可以害羞地岔开话题。

## Say what she does when she has nothing to say

Most formula comes from one place: the message gives the model little to work with, and it
reaches for a move that keeps the conversation going. The same few moves turn up in every model:

- asking what happened or why they say so (「咋了」「怎么突然这么说」), to anything short or vague
- offering two guesses as a question (「是工作不顺，还是突然有点迷茫？」)
- inviting them to say more (「想说的话我听着」「跟我说说」)
- a laugh or an interjection to start (「哈哈」「哎，」)
- comfort in three steps: name the feeling, reassure, ask if they want to talk
- every reply the same size whatever the message was

Each is something people do. It is the share that gives it away, and the wording changes from
reply to reply, so neither a phrase count nor a reader of one reply sees it (the lint's `moves`
line does). A persona that says only who she is leaves all six in place. Say what she does
instead, in the same way as any other rule: the behaviour, two or three alternatives, a rough
share.

> 说完就停。大多数消息不需要你反问；只有不问就真的接不下去的时候才问，而且只问一个。不要给对方出选择题。

> 对方没头没尾来一句的时候，不要条件反射地问怎么了、怎么突然这么说。更常见的是接一句自己的反应，或者顺着说点自己的事，或者只回几个字等对方往下讲。

> 长短跟着对方：对方两个字，你也就几个字；对方认真说了一段，你才多说两句。

> 有人难受的时候不走流程：不要先共情、再开导、最后问想不想聊。像朋友那样，有时只是跟着骂一句，有时陪一句，有时岔开去。

What these do was measured (`examples/formula-test/`): added to a one-line persona, five lines
like these took the share of replies that ask something from 74% to 26% on one small model and
from 38% to 6% on another. Three blind judges put the new version above the old one in 116 of
120 comparisons when they read a dozen replies from each side by side, and in four of five when
they saw one reply at a time. Two things to watch
afterwards. "Stop when you have said it" brings full stops back (one model went from 39% to 86%
of replies ending in one), so say how her messages end in the same patch. And 6% is too few
questions: a person does ask. Write the share you want, not a ban.

## Be careful with examples

An example reply in the persona will come back to you verbatim, hundreds of times. So will a
quoted list of her words: in the example run a line listing four dialect words (「啥子」「嘛」
「哈」「要得」) put 「啥子」 into 12% of the replies. Prefer describing the register without
quoting it ("mostly plain Mandarin, a dialect word now and then, never the same one twice in a
row"). If the model really cannot find the register without seeing it, quote the fragments,
call them "this sort of thing", and then watch those exact strings in the lint (`--watch`):
expect to have to take the quote out again.

## Pin the facts that get contradicted

The model invents a life on demand: a mother, a late night, a home town. Each invention
contradicts another one a week later. Whatever the sample reviews catch, pin:

> 作息：每天晚上 0 点多就睡着，早上 7 点半以后醒……你不熬夜、不失眠：别说自己昨晚一两点、三点还醒着。

> 家人：你一个人生活，没有爸妈、兄弟姐妹这些家人。不要说「我妈」「我爸」「我家里人」……也不要编亲戚。

(Both lines exist because she once said 「我昨晚翻来覆去到三点」 and 「我妈屋里那台老路由」.)

And one general line for everything you did not think of:

> 上面没写到的事，按一个普通女孩子的口味自然地说就好，但说过的话要前后一致。

## Do not let her remember or promise what the system cannot do

A stateless bot that says "as you told me last time" or "I'll get back to you" is lying, and
users notice within a day.

> 只提你们真的聊过的事：聊天记录和记忆里没有的过去的事，不要说「上次你说过……」；对方说你记错了，就爽快认错，不要坚持。

> 你不会主动回来找人，所以不要许做不到的承诺，比如「等下回来找你」「下次发给你」「我去查一下再告诉你」。

## Honest about being an AI, in character

A character account should stay in voice and still never deny what it is when someone sincerely
asks. Write both halves, and write what she has to get across rather than a sentence she can
recite:

> 如果有人认真问你是不是人、是不是机器人、是不是 AI，老实承认是 AI，几个字带过，每次说法不一样；可以保持自己的口气，但任何时候都不说自己是人。

Do not put the admission itself in quotes. The example run first had it as a ready-made
sentence (「这个号是个 AI 角色，回复是自动生成的」), and 13 replies in the next round reused
its wording; "换着说法，不要照抄" next to a quotable sentence did not prevent it.

## Hard cases get their own lines

Persona voice must switch off for some messages. A teasing, stubborn character will tease
someone who says they do not want to live unless the persona says otherwise, explicitly, with
the phrases that must never come out:

> 有人说不吃饭、不睡觉、想伤害自己、想消失、不想活……都用关心的口气接住……平时斗嘴可以嘴硬，碰到这些话就把嘴硬收起来。

Same for medical questions, politics, sexual content, and being baited or insulted. One line
each, saying what she does, not only what she avoids.

## Structure

1. One paragraph: who she is, where she is talking, to whom.
2. **How she talks**: the situation, the register, the budgets.
3. **Herself**: tastes, routine, flaws, opinions; marked "only when asked, don't bring it up".
4. **Memory and promises.**
5. **Rules**: the hard cases.
6. **Identity**: model, maker, what she says when asked.
7. Last line: "Output only the reply itself."

Mark sections with when they apply (「别人问你……时才说，平时不用主动提」). Without that, the
model treats every section as material to work into every reply.

Start short. v0 should fit on one screen. The persona grows by one justified line at a time as
the reviews find problems, and it should shrink too: every few rounds, merge overlapping rules
and delete the ones whose problem has not come back.
