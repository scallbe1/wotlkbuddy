"""End a session in a test after so many cycles, whatever they got done."""


def stop_after(session, cycles):
    session.args.max_cycles = 80
    pause, seen = session.pause_after_empty_cycles, []

    def counted():
        pause()
        seen.append(1)
        session.quick_cycles = 80 if len(seen) > cycles else 0
    session.pause_after_empty_cycles = counted
