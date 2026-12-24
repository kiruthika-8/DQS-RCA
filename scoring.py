WEIGHTS = {

    "accuracy": 0.15,
    "completeness": 0.15,
    "consistency": 0.15,
    "timeliness": 0.10,
    "uniqueness": 0.15,
    "validity": 0.15,
    "integrity": 0.15

}


def calculate_score(validation_results):

    scores = {}

    for dimension, passed in validation_results.items():

        scores[dimension] = (
            100 if passed else 0
        )

    overall = sum(
        scores[key] * WEIGHTS[key]
        for key in WEIGHTS
    )

    return round(overall, 2), scores


def get_category(score):

    if score >= 90:
        return "Excellent"

    elif score >= 75:
        return "Good"

    elif score >= 50:
        return "Needs Improvement"

    return "Poor"