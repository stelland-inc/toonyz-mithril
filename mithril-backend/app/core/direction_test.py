"""Direction test page constants (#1165). Pure: no Firestore, no provider calls."""

# Fixed project id every direction-test job runs under; there is no project doc behind it.
PROJECT_ID = "direction-test"
# Seedance lengths a PD may pick (12 and 15 are multi-shot slots, left out).
DURATIONS = (5, 8, 10)
# Seedance takes 9 images; the start frame is one of them.
MAX_REFERENCES = 8
MAX_PROMPT_CHARS = 4000
