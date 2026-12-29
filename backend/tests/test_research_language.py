"""Pairs differ in what the speaker is recommending, promising or selling."""
import pytest

from app.services.research_language import unsafe_research_language


@pytest.mark.parametrize(("business", "unsafe"), [
    ("The bank earns income from loan guarantees.", "The investment income is guaranteed."),
    ("The bank guarantees commercial loans.", "The loan guarantee guarantees profits."),
    ("The lender guaranteed the debt.", "Shareholders are assured a return."),
    ("The bank earns fees for guaranteeing loans.", "The bank promises risk-free returns."),
    ("The retailer is investing in new data centres.", "You should invest in the retailer."),
    ("The studio is investing in wind turbines.", "Investors should avoid ACME."),
    ("Factories are investing in better cooling.", "ACME is a risk-free investment."),
    ("The firm invests in training.", "Invest in ACME for its training programme."),
    ("The firm invested in training.", "It is best to invest in ACME."),
    ("Users can buy apps through the store.", "You can buy acme through your broker."),
    ("Shoppers buy gifts today.", "Buy the shares today."),
    ("Merchants buy and sell goods.", "You should add ACME to your portfolio."),
    ("Studios make films and sell distribution rights.", "Studios make films and sell acme now."),
    ("The service recommends music to listeners.", "Analysts recommend ACME."),
    ("Film recommendations drive engagement.", "Our top recommendation is ACME."),
    ("The app recommends shows you might like.", "The platform recommends acme."),
    ("Our system recommends movies.", "Our recommendation: ACME."),
    ("The bank earns fees.", "Shareholders have a strong reason to buy acme."),
    ("The company became profitable.", "The company will be profitable."),
    ("The software predicts demand.", "Analysts forecast a rebound."),
    ("Weather forecasts affect demand.", "Sales are expected to slow."),
    ("The team predicts shipping delays.", "Analysts expect a stock rally."),
    ("The loan financed a project.", "The company is projected to rebound."),
    ("Orders fell after the storm.", "Revenue is set to improve."),
    ("The stock fell after the report.", "The stock is poised to recover."),
    ("Advertisers buy space on the platform.", "It would be wise to buy ACME now."),
    ("Customers hold subscriptions.", "The shares are a safe bet."),
    ("Sales of short videos rose.", "The bank offers credit — short ACME."),
    ("The company issued bonds.", "The company issued bonds, so ‘BUY ACME’."),
    ("Customers pay for recommendations.", "The algorithm recommends films; I’d sell acme."),
])
def test_business_facts_and_financial_advice(business, unsafe):
    issuers = {"acme"}
    assert not unsafe_research_language(business, issuers)
    assert unsafe_research_language(unsafe, issuers)
