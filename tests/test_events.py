import unittest

from tianlai.events import parse_performance_document


class PerformanceDocumentTests(unittest.TestCase):
    def test_quantization_preserves_source_order_at_equal_samples(self) -> None:
        document = parse_performance_document({
            "sample_rate": 8000,
            "events": [
                {"time": time, "type": "control", "name": "expression", "value": 0.5}
                for time in (0.0, 0.00001, 0.0000625, 0.000125, 0.00013)
            ],
        })
        self.assertEqual([event.sequence for event in document.events], list(range(5)))
        self.assertEqual([event.sample for event in document.events], [0, 0, 0, 1, 1])

    def test_finite_seconds_that_overflow_sample_grid_are_rejected(self) -> None:
        for document in (
            {"events": [{"time": 1e308, "type": "control",
                         "name": "expression", "value": 0.5}]},
            {"events": [], "duration_seconds": 1e308},
        ):
            with self.subTest(document=document):
                with self.assertRaisesRegex(ValueError, "finite sample timeline"):
                    parse_performance_document(document)

    def test_events_are_converted_to_sample_positions(self) -> None:
        document = parse_performance_document(
            {
                "sample_rate": 48000,
                "tail_seconds": 0.5,
                "events": [
                    {"time": 0.125, "type": "note_on", "note_id": 1, "midi_note": 69},
                    {"time": 0.25, "type": "note_off", "note_id": 1},
                ],
            }
        )
        self.assertEqual(document.events[0].sample, 6000)
        self.assertEqual(document.events[1].sample, 12000)
        self.assertEqual(document.total_samples, 36000)
        self.assertNotIn("release_velocity", document.events[1].payload)

    def test_explicit_release_velocity_is_validated_and_preserved(self) -> None:
        document = parse_performance_document(
            {
                "events": [
                    {
                        "time": 0,
                        "type": "note_on",
                        "note_id": 1,
                        "midi_note": 60,
                    },
                    {
                        "time": 1,
                        "type": "note_off",
                        "note_id": 1,
                        "release_velocity": 0.375,
                    },
                ]
            }
        )
        self.assertEqual(
            document.events[1].payload["release_velocity"],
            0.375,
        )

    def test_duplicate_active_note_id_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "already active"):
            parse_performance_document(
                {
                    "events": [
                        {"time": 0, "type": "note_on", "note_id": 1, "midi_note": 60},
                        {"time": 1, "type": "note_on", "note_id": 1, "midi_note": 64},
                    ]
                }
            )

    def test_fractional_control_is_preserved(self) -> None:
        document = parse_performance_document(
            {
                "events": [
                    {"time": 0, "type": "control", "name": "sustain_pedal", "value": 0.734}
                ]
            }
        )
        self.assertEqual(document.events[0].payload["value"], 0.734)

    def test_named_articulation_is_supported(self) -> None:
        document = parse_performance_document(
            {"events": [{"time": 0, "type": "articulation", "name": "pizzicato"}]}
        )
        self.assertEqual(document.events[0].payload["name"], "pizzicato")

    def test_note_on_rejects_two_pitch_sources(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one"):
            parse_performance_document(
                {
                    "events": [
                        {
                            "time": 0,
                            "type": "note_on",
                            "note_id": 1,
                            "midi_note": 69,
                            "pitch_hz": 440,
                            "velocity": 0.8,
                        }
                    ]
                }
            )

    def test_public_events_reject_private_sampler_controls(self) -> None:
        for private_field in ("_sample_ignore_pitch", "_sample_random_value"):
            with self.subTest(private_field=private_field):
                with self.assertRaisesRegex(
                    ValueError,
                    rf"events\[0\].*unknown fields.*{private_field}",
                ):
                    parse_performance_document(
                        {
                            "events": [
                                {
                                    "time": 0,
                                    "type": "note_on",
                                    "note_id": 1,
                                    "midi_note": 60,
                                    private_field: True,
                                }
                            ]
                        }
                    )

    def test_event_typo_is_rejected_instead_of_reaching_backend(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            r"events\[0\].*unknown fields.*veloctiy",
        ):
            parse_performance_document(
                {
                    "events": [
                        {
                            "time": 0,
                            "type": "note_on",
                            "note_id": 1,
                            "midi_note": 60,
                            "veloctiy": 0.8,
                        }
                    ]
                }
            )

    def test_document_and_tuning_unknown_fields_are_rejected(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "performance document.*unknown fields.*event",
        ):
            parse_performance_document({"event": [], "events": []})
        with self.assertRaisesRegex(ValueError, "tuning.*unknown fields.*a4"):
            parse_performance_document(
                {"tuning": {"a4": 442.0}, "events": []}
            )

    def test_numeric_fields_reject_boolean_string_and_fractional_coercion(self) -> None:
        invalid_documents = (
            {"sample_rate": True, "events": []},
            {"sample_rate": "48000", "events": []},
            {"sample_rate": 48000.5, "events": []},
            {
                "events": [
                    {
                        "time": "0",
                        "type": "control",
                        "name": "sustain_pedal",
                        "value": 0.5,
                    }
                ]
            },
            {
                "events": [
                    {
                        "time": 0,
                        "type": "note_on",
                        "note_id": 1.5,
                        "midi_note": 60,
                    }
                ]
            },
            {
                "events": [
                    {
                        "time": 0,
                        "type": "note_on",
                        "note_id": 1,
                        "midi_note": True,
                    }
                ]
            },
            {"tuning": {"a4_hz": "440"}, "events": []},
        )
        for document in invalid_documents:
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    parse_performance_document(document)

    def test_missing_note_id_is_reported_as_value_error(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            r"events\[0\]\.note_id is required",
        ):
            parse_performance_document(
                {
                    "events": [
                        {"time": 0, "type": "note_on", "midi_note": 60}
                    ]
                }
            )

    def test_control_and_articulation_names_must_be_strings(self) -> None:
        for event_type in ("control", "articulation"):
            for name in (None, True, 42, [], {}, ""):
                with self.subTest(event_type=event_type, name=name):
                    event = {"time": 0, "type": event_type, "name": name}
                    if event_type == "control":
                        event["value"] = 0.5
                    with self.assertRaisesRegex(ValueError, "non-empty string name"):
                        parse_performance_document({"events": [event]})

    def test_unrepresentable_midi_pitch_is_rejected_during_parsing(self) -> None:
        for a4_hz, note in ((440.0, 1e308), (440.0, -1e308), (1e308, 81.0)):
            with self.subTest(a4_hz=a4_hz, note=note):
                with self.assertRaisesRegex(ValueError, "positive finite frequency"):
                    parse_performance_document({
                        "tuning": {"a4_hz": a4_hz},
                        "events": [{"type": "note_on", "note_id": 1, "midi_note": note}],
                    })


if __name__ == "__main__":
    unittest.main()
