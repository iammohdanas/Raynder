from ai.agents.intent_classifier import IntentClassifier


def test_general_intents():

    classifier = IntentClassifier()

    queries = [
        "Show me all pending tenders.",
        "Which tenders have crossed their deadlines?",
        "What tasks are pending with Dharmendra?",
        "Show all tenders from SJVN.",
    ]

    for query in queries:

        result = classifier.classify(
            query=query,
            scope="all_tenders",
        )

        print("\nQuery:", query)
        print("Intent:", result.intent)
        print("Confidence:", result.confidence)
        print("Reason:", result.reason)


def test_tender_intents():

    classifier = IntentClassifier()

    queries = [
        "What is the project capacity?",
        "Summarize this tender.",
        "Check our PQ eligibility.",
        "Give me a complete analysis of this tender.",
    ]

    for query in queries:

        result = classifier.classify(
            query=query,
            scope="tender",
        )

        print("\nQuery:", query)
        print("Intent:", result.intent)
        print("Confidence:", result.confidence)
        print("Reason:", result.reason)


if __name__ == "__main__":

    test_general_intents()
    test_tender_intents()