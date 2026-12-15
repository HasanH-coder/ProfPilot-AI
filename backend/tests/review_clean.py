"""A logistic-regression lecture written the way the new writer rules ask (full sentences, one running example whose
numbers agree from slide to slide), after the Beamer deck the user rated better than ours. Shared by the tests and
by a script that lays it out in both templates for a side-by-side look."""

from app.powerpoint.schema import DeckSpec
from tests.powerpoint_samples import draft

SIGMOID = r"p=\sigma(z)=\frac{1}{1+e^{-z}}"

LECTURE = [
    draft("Logistic Regression", layout="title", points=["Predicting the probability of spam"]),
    draft(
        "Should this email go to spam?",
        focus="73.1%",
        points=[
            "An email contains four links, and its sender has never written to you before.",
            "Logistic regression turns features like these into a probability that the message is spam.",
            "This fictional example uses illustrative coefficients and email counts.",
        ],
    ),
    draft(
        "The model starts with a linear score",
        points=["Let Y = 1 mean spam and Y = 0 mean legitimate mail."],
        latex=r"z=\beta_0+\beta_1 x_1+\beta_2 x_2",
        table=[
            ["Term", "Meaning", "Coefficient"],
            ["Intercept", "Known sender with no links", "−3.0"],
            ["x1", "Number of links", "+0.6"],
            ["x2", "1 for a new sender, 0 for a known sender", "+1.6"],
        ],
    ),
    draft(
        "The sigmoid turns a score into a probability",
        plot="sigmoid",
        latex=SIGMOID,
        points=[
            "The output stays between 0 and 1 for every finite score.",
            "A score of zero gives a 50% probability, where the curve is steepest.",
        ],
    ),
    draft(
        "Four links and a new sender",
        layout="example",
        focus="73.1%",
        latex=r"z=-3+0.6(4)+1.6(1)=1 \\ p=\frac{1}{1+e^{-1}}\approx 0.731",
        points=[
            "The score adds the intercept to each feature times its coefficient.",
            "The sigmoid turns z = 1 into a 73.1% chance of spam.",
            "For a known sender, the same four links give z = −0.6 and p ≈ 35.4%.",
        ],
    ),
    draft(
        "Each extra link multiplies the odds by 1.82",
        latex=r"\log\left(\frac{p}{1-p}\right)=z",
        table=[["Links", "Odds", "Probability"], ["3", "1.49", "59.9%"], ["4", "2.72", "73.1%"], ["5", "4.95", "83.2%"]],
        points=[
            "The score equals the log of the odds that an email is spam.",
            "Each extra link multiplies the odds by 1.82 when sender status stays fixed.",
        ],
    ),
    draft(
        "When does a new sender's email reach 50%?",
        layout="exercise",
        answer="b",
        explanation="z = −1.4 + 0.6 × 3 = 0.4, the first score above 0",
        points=["How many links push a new sender's email past a 50% chance of spam?", "a) 1", "b) 3", "c) 5"],
    ),
    draft(
        "Confident mistakes carry a larger penalty",
        latex=r"\mathcal{L}=-\frac{1}{n}\sum_{i=1}^{n}\left[y_i\log p_i+(1-y_i)\log(1-p_i)\right]",
        points=[
            "Training adjusts the coefficients to minimize the average log loss over labeled emails.",
            "For a spam email, predicting 0.90 costs 0.105, while predicting 0.10 costs 2.303.",
        ],
    ),
    draft(
        "The cutoff decides where the email goes",
        plot="threshold",
        categories=["4 links, new", "4 links, known", "6 links, new"],
        series=[{"name": "Probability of spam", "values": [0.731, 0.354, 0.891]}, {"name": "Cutoff", "values": [0.5] * 3}],
        points=[
            "Move an email to spam when its probability meets the cutoff.",
            "At a 50% cutoff the email with four links goes to spam; at 80% it stays in the inbox.",
        ],
    ),
    draft(
        "The confusion matrix at a 50% cutoff",
        table=[["Actual class", "Flagged", "Inbox"], ["Spam", "16", "4"], ["Legitimate", "8", "72"]],
        points=[
            "Of 24 flagged messages, 16 are spam, so precision is 66.7%.",
            "The filter catches 16 of 20 spam emails, so recall is 80%.",
        ],
    ),
    draft(
        "Which cutoff would you choose?",
        table=[
            ["Cutoff", "False alarms", "Missed spam", "Precision", "Recall"],
            ["50%", "8", "4", "66.7%", "80%"],
            ["80%", "2", "8", "85.7%", "60%"],
        ],
        points=[
            "Raising the cutoff saves six legitimate messages but lets four more spam emails through.",
            "If a false alarm costs twice a miss, the total cost falls from 20 to 12 units.",
        ],
    ),
    draft(
        "The email with four links stays in the inbox",
        layout="summary",
        points=[
            "The sigmoid turns a linear score into a probability: 73.1% for our email.",
            "One more link multiplies the odds of spam by 1.82.",
            "The cutoff and the cost of each error decide where the email goes.",
        ],
    ),
]


def lecture_deck(template: str = "clean") -> DeckSpec:
    from app.powerpoint.layouts import default_theme

    return DeckSpec(title="Logistic Regression", course="CMPS 261 Machine Learning", theme=default_theme(template))
