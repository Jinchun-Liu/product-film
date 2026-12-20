"""Use the existing storyboard compiler with the 1.0 director's handbook."""
import board


if __name__ == "__main__":
    # Append only. The original handbook links to cinematography by its index.
    board.GUIDES.extend([
        ("导演访谈与交接", "references/director-session.md"),
        ("视觉探索与逆向实现", "references/look-development.md"),
        ("动态预演与独立审片", "references/screening.md"),
        ("异步分段审片", "references/async-review.md"),
    ])
    board.main()
