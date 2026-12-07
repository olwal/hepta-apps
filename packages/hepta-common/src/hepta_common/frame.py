"""Seven-level frames, in percent (0-100), indexed by board position 0..6.

Apps work in whole percent because the useful range is easy to read that way: the
fluid barely moves below ~30 % and fully responds at ~50 %. Senders convert to the
wire format (OSC floats 0.0-1.0, or bytes 0-255).
"""

NUM_POSITIONS = 7
CENTRE = 6
POSITION_NAMES = ("top-left", "top-right", "right", "bottom-right", "bottom-left", "left", "centre")

Frame = tuple[int, int, int, int, int, int, int]


def single(position: int, level: int) -> Frame:
    """A frame with one position lit, the rest off (the board drives one coil at a time)."""
    if not 0 <= position < NUM_POSITIONS:
        raise ValueError(f"position {position} out of range 0..{NUM_POSITIONS - 1}")
    if not 0 <= level <= 100:
        raise ValueError(f"level {level} out of range 0..100")
    levels = [0] * NUM_POSITIONS
    levels[position] = level
    return tuple(levels)  # type: ignore[return-value]


def format_header(labels: tuple[str, ...]) -> str:
    """Column labels aligned with format_frame, one per position."""
    return " ".join(f"{label[:4]:>4}" for label in labels)


def format_frame(frame: Frame) -> str:
    """'  72    .    .    .    .    .    .' -- zeros shown as dots so the lit one stands out."""
    return " ".join(f"{v:>4}" if v else "   ." for v in frame)
