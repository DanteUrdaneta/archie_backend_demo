"""
Macro calculator using the Mifflin-St Jeor formula for TDEE.
Called at onboarding completion to set target_calories, protein, carbs, fat.
"""


ACTIVITY_MULTIPLIERS = {
    "beginner":     1.375,  # lightly active
    "intermediate": 1.55,   # moderately active
    "advanced":     1.725,  # very active
    "athlete":      1.9,
}

GOAL_ADJUSTMENTS = {
    "Build Lean Muscle":            +300,
    "Burn Fat & Get Lean":          -400,
    "Body Recomposition":            0,
    "Increase Strength & Power":    +200,
    "Improve Endurance & Fitness":  -150,
    # brief values
    "lean_muscle":   +300,
    "fat_loss":      -400,
    "recomp":         0,
    "strength":      +200,
    "endurance":     -150,
}

PACE_MULTIPLIERS = {
    "slow":       0.5,
    "balanced":   1.0,
    "aggressive": 1.5,
}


def calculate_macros(
    weight_lbs: float,
    height_inches: float,
    age: int,
    sex: str,
    fitness_level: str,
    primary_goal: str,
    pace: str = "balanced",
) -> dict:
    """
    Returns dict with target_calories, target_protein, target_carbs, target_fat.
    """
    weight_kg = weight_lbs * 0.453592
    height_cm = height_inches * 2.54

    # Mifflin-St Jeor BMR
    if sex and sex.lower() in ("male", "m"):
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
    else:
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age - 161

    # TDEE
    multiplier = ACTIVITY_MULTIPLIERS.get(fitness_level.lower() if fitness_level else "beginner", 1.375)
    tdee = bmr * multiplier

    # Goal adjustment
    base_adjustment = GOAL_ADJUSTMENTS.get(primary_goal, 0)
    pace_factor = PACE_MULTIPLIERS.get(pace.lower() if pace else "balanced", 1.0)
    adjustment = base_adjustment * pace_factor

    target_calories = round(tdee + adjustment)

    # Macro split
    # Protein: 1g per lb bodyweight
    target_protein = round(weight_lbs)
    protein_cals = target_protein * 4

    # Fat: 25% of total calories
    target_fat = round((target_calories * 0.25) / 9)
    fat_cals = target_fat * 9

    # Carbs: remaining
    remaining_cals = target_calories - protein_cals - fat_cals
    target_carbs = max(0, round(remaining_cals / 4))

    return {
        "target_calories": target_calories,
        "target_protein": target_protein,
        "target_carbs": target_carbs,
        "target_fat": target_fat,
    }
