import csv
import os
from functools import lru_cache

# Path to the CSV relative to this file
_CSV_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'exercises.csv')

# Equipment normalization map — maps profile equipment values to CSV values
_EQUIPMENT_MAP = {
    'barbell':          'Barbell',
    'dumbbells':        'Dumbbells',
    'dumbbells':        'Dumbbells',
    'cables':           'Machine',
    'machines':         'Machine',
    'machine':          'Machine',
    'resistance bands': 'Resistance Bands',
    'no equipment':     'No Equipment',
    'bodyweight':       'No Equipment',
}

_LEVEL_ORDER = {'Beginner': 0, 'Intermediate': 1, 'Advanced': 2}


@lru_cache(maxsize=1)
def _load_all() -> list[dict]:
    """Loads the full CSV once and caches it in memory."""
    exercises = []
    with open(_CSV_PATH, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            exercises.append({
                'name':          row['Exercise Name'].strip(),
                'muscle_group':  row['Muscle Group'].strip(),
                'workout_type':  row['Workout Type'].strip(),
                'equipment':     row['Equipment'].strip(),
                'level':         row['Fitness Level'].strip(),
                'injury_safe':   row['Modified for Injury'].strip().lower() == 'yes',
            })
    return exercises


def get_exercises_for_profile(
    equipment: list[str],
    location: str,
    fitness_level: str,
    has_limitations: bool,
) -> list[dict]:
    """
    Returns exercises valid for this user's profile.

    Filters by:
    - Equipment available (including No Equipment / bodyweight always)
    - Location (Gym / Home / Both)
    - Fitness level (user gets their level and below)
    - If user has limitations, only injury-safe exercises are returned
    """
    all_ex = _load_all()

    # Build the set of valid equipment strings from the CSV
    valid_equipment = {'No Equipment'}  # bodyweight always available

    if equipment:
        for eq in equipment:
            normalized = _EQUIPMENT_MAP.get(eq.lower().strip())
            if normalized:
                valid_equipment.add(normalized)
    elif location == 'gym':
        valid_equipment.update(['Barbell', 'Dumbbells', 'Machine', 'Resistance Bands'])
    elif location == 'home':
        valid_equipment.update(['Dumbbells', 'Resistance Bands'])

    # User level ceiling
    user_level_num = _LEVEL_ORDER.get(fitness_level, 1)

    # Valid workout types based on location
    if location == 'gym':
        valid_types = {'Gym', 'Both'}
    elif location == 'home':
        valid_types = {'Home', 'Both'}
    else:
        valid_types = {'Gym', 'Home', 'Both'}

    result = []
    for ex in all_ex:
        # Skip cardio — those are handled separately
        if ex['muscle_group'] == 'Cardio':
            continue
        # Equipment check
        if ex['equipment'] not in valid_equipment:
            continue
        # Location/type check
        if ex['workout_type'] not in valid_types:
            continue
        # Level check
        if _LEVEL_ORDER.get(ex['level'], 1) > user_level_num:
            continue
        # Injury check
        if has_limitations and not ex['injury_safe']:
            continue
        result.append(ex)

    return result


def get_cardio_for_profile(
    equipment: list[str],
    location: str,
    has_limitations: bool,
) -> list[dict]:
    """
    Returns cardio exercises valid for this user's profile.
    """
    all_ex = _load_all()

    valid_equipment = {'No Equipment'}
    if equipment:
        for eq in equipment:
            normalized = _EQUIPMENT_MAP.get(eq.lower().strip())
            if normalized:
                valid_equipment.add(normalized)
    elif location == 'gym':
        valid_equipment.update(['Barbell', 'Dumbbells', 'Machine', 'Resistance Bands'])
    elif location == 'home':
        valid_equipment.update(['Dumbbells', 'Resistance Bands'])

    if location == 'gym':
        valid_types = {'Gym', 'Both'}
    elif location == 'home':
        valid_types = {'Home', 'Both'}
    else:
        valid_types = {'Gym', 'Home', 'Both'}

    result = []
    for ex in all_ex:
        if ex['muscle_group'] != 'Cardio':
            continue
        if ex['equipment'] not in valid_equipment:
            continue
        if ex['workout_type'] not in valid_types:
            continue
        if has_limitations and not ex['injury_safe']:
            continue
        result.append(ex)

    return result


def format_exercise_list_for_prompt(exercises: list[dict]) -> str:
    """
    Formats the exercise list as a compact string for injection into the GPT prompt.
    Groups by muscle group for readability.
    """
    grouped: dict[str, list[str]] = {}
    for ex in exercises:
        mg = ex['muscle_group']
        if mg not in grouped:
            grouped[mg] = []
        grouped[mg].append(ex['name'])

    lines = []
    for mg, names in sorted(grouped.items()):
        lines.append(f"{mg}: {', '.join(names)}")

    return '\n'.join(lines)