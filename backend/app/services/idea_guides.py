"""Hand-written examples. No model or live filing access is needed to open one."""
import re

from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany


_POWER = ResearchIdea(
    mode="guide",
    question="Who supplies the electricity and equipment AI data centres need?",
    title="From the power station to the server rack",
    explanation=(
        "Running AI software takes electricity, and busy servers give off heat. A data centre needs "
        "a steady supply of power, equipment to move it safely through the building and a way to "
        "cool the servers. Different companies get paid at each step."
    ),
    counterpoint=(
        "A planned data centre can spend years waiting for a grid connection. An equipment order "
        "can slip, and a power producer may have to spend heavily before it earns anything."
    ),
    companies=[
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1868275/000186827526000032/ceg-20251231.htm",
            ticker="CEG", name="Constellation Energy", role="Generates electricity",
            connection="Microsoft signed an agreement for power from a nuclear plant that Constellation plans to restart.",
            check="Look for the Crane plant in the annual report. What approvals and construction work stand between the agreement and power delivery?",
        ),
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1551182/000155118226000007/etn-20251231.htm",
            ticker="ETN", name="Eaton", role="Distributes power inside the building",
            connection="Eaton makes the equipment that routes electricity to different parts of a data centre and cuts power when a circuit fails.",
            check="Read the Electrical Americas sales discussion. Does Eaton attribute growth to data centres or to other customers?",
        ),
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1674101/000167410126000008/vrt-20251231.htm",
            ticker="VRT", name="Vertiv", role="Keeps servers cool and running",
            connection="Vertiv supplies cooling systems that draw heat away from densely packed servers, along with backup power equipment.",
            check="Compare orders waiting to be filled with sales. What does Vertiv say about customers delaying or cancelling orders?",
        ),
    ],
)

_CARDS = ResearchIdea(
    mode="guide",
    question="Who earns money when I pay by card?",
    title="Where the shop’s card fee goes",
    explanation=(
        "A shop usually receives a little less than the price you pay. Its payment processor "
        "helps accept the card, a network carries the payment request and your bank decides "
        "whether to approve it. Each can earn a fee. These are examples of those jobs, not "
        "a list of everyone involved in your particular purchase."
    ),
    counterpoint=(
        "More taps don’t always mean more profit. A bank may pay out more in rewards, "
        "and a processor may charge a big shop less for each payment."
    ),
    companies=[
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1633917/000163391726000024/pypl-20251231.htm",
            ticker="PYPL", name="PayPal", role="Accepts payments for shops",
            connection="PayPal’s Braintree service lets online shops accept cards. PayPal earns fees for processing the payments.",
            check="Compare transaction revenue with the total value of payments. Does PayPal explain how the mix of shops affects its fees?",
        ),
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1403161/000140316125000089/v-20250930.htm",
            ticker="V", name="Visa", role="Runs a payment network",
            connection="Visa carries payment messages between financial institutions and charges for using its network. It doesn’t lend you the money.",
            check="Compare the number of transactions Visa processed with its data processing revenue. Did the two move together?",
        ),
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/19617/000162828026008131/jpm-20251231.htm",
            ticker="JPM", name="JPMorgan Chase", role="Issues cards",
            connection="When you use a Chase card, the bank can earn a fee called interchange. That’s separate from any interest you pay on a balance.",
            check="Find the note on card income. Which rewards and payments to partners reduce what Chase keeps?",
        ),
    ],
)

_MEMBERSHIP = ResearchIdea(
    mode="guide",
    question="Why do some companies charge a membership fee?",
    title="What a membership buys on both sides",
    explanation=(
        "Members pay up front for something they expect to use often, like lower prices or fast "
        "delivery. The company gets an income stream separate from individual purchases and "
        "gives customers a reason to come back."
    ),
    counterpoint=(
        "The people who renew may also be the most expensive to serve. Higher fees can mask "
        "a fall in renewals, and benefits such as delivery cost money every time someone uses them."
    ),
    companies=[
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/909832/000090983225000101/cost-20250831.htm",
            ticker="COST", name="Costco", role="Charges for access to warehouse prices",
            connection="Costco earns a membership fee before a shopper fills a trolley. Keeping prices low gives shoppers a reason to renew.",
            check="Compare paid memberships, renewal rates and fee income. Did income rise because more people joined or because the fee changed?",
        ),
        ResearchIdeaCompany(
            filing_url="https://www.sec.gov/Archives/edgar/data/1018724/000101872426000004/amzn-20251231.htm",
            ticker="AMZN", name="Amazon", role="Bundles delivery and entertainment",
            connection="Customers can shop without Prime. The fee pays for a bundle of benefits, including faster delivery and access to video.",
            check="Find subscription services in the annual report. What else is included alongside Prime, and can you tell how much Prime alone earns?",
        ),
    ],
)


def _key(question: str) -> str:
    return re.sub(r"[^\w]+", " ", question.casefold()).strip().replace("centers", "centres")


# Whole questions only: a shared word like "card" or "AI" is not enough to answer
# a different question with a prepared example.
_GUIDES = {
    _key(question): guide
    for guide, aliases in (
        (_POWER, (
            "Who powers AI data centres?",
            "Who supplies power to AI data centres?",
            "Who supplies electricity to AI data centres?",
            "Who supplies the power and equipment AI data centres need?",
            "I think the world will need significantly more electricity because of AI. How could I invest in that idea?",
        )),
        (_CARDS, (
            "Who makes money when I pay by card?",
            "Who gets paid when I use my card?",
            "Who earns money when I pay by credit card?",
        )),
        (_MEMBERSHIP, (
            "Why do companies charge membership fees?",
            "Why do some companies charge membership fees?",
            "Why do companies charge a membership fee?",
        )),
    )
    for question in (guide.question, *aliases)
}


def find_guide(question: str) -> ResearchIdea | None:
    guide = _GUIDES.get(_key(question))
    return guide.model_copy(update={"question": question}) if guide else None
