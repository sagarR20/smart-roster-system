from db import get_connection, reset_database


def seed_database() -> dict:
    """Reset the database and populate it with realistic D2C operations sample data."""
    reset_database()

    with get_connection() as conn:
        # 1. Create 4 Operational Pods
        pod_names = [
            "Pod Alpha (Beauty & Wellness)",
            "Pod Beta (Fashion & Apparel)",
            "Pod Gamma (Food & Nutrition)",
            "Pod Delta (Home & Lifestyle)",
        ]
        pod_ids = {}
        for name in pod_names:
            cur = conn.execute("INSERT INTO pods (name) VALUES (?)", (name,))
            pod_ids[name] = cur.lastrowid

        # 2. Create 4 Core Processes
        processes = [
            ("CS", "Customer Support"),
            ("ACC", "Abandoned Cart Conversions"),
            ("NDR", "Non-Delivery Report Management"),
            ("RET", "Retention & Repeat Orders"),
        ]
        proc_ids = {}
        for code, name in processes:
            cur = conn.execute(
                "INSERT INTO processes (code, name) VALUES (?, ?)", (code, name)
            )
            proc_ids[code] = cur.lastrowid

        # 3. Create 32 Employees (4 Pod Leads + 28 Agents = 8 per pod)
        # preferred_weekly_off: 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
        employees_data = [
            # Pod Alpha
            ("Aarav Mehta", "aarav.mehta@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Pod Lead", 6),
            ("Priya Nair", "priya.nair@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 6),
            ("Rohan Deshmukh", "rohan.deshmukh@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 0),
            ("Sneha Kulkarni", "sneha.kulkarni@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 6),
            ("Vikram Joshi", "vikram.joshi@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 1),
            ("Ananya Iyer", "ananya.iyer@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 6),
            ("Kabir Malhotra", "kabir.malhotra@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 2),
            ("Meera Pillai", "meera.pillai@datastraw.demo", "Pod Alpha (Beauty & Wellness)", "Agent", 6),
            # Pod Beta
            ("Devansh Kapoor", "devansh.kapoor@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Pod Lead", 6),
            ("Nisha Verma", "nisha.verma@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 6),
            ("Arjun Reddy", "arjun.reddy@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 3),
            ("Pooja Sharma", "pooja.sharma@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 6),
            ("Siddharth Rao", "siddharth.rao@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 0),
            ("Tanya Chatterjee", "tanya.chatterjee@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 6),
            ("Karan Bhatia", "karan.bhatia@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 4),
            ("Ritika Sen", "ritika.sen@datastraw.demo", "Pod Beta (Fashion & Apparel)", "Agent", 6),
            # Pod Gamma
            ("Manish Tiwari", "manish.tiwari@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Pod Lead", 6),
            ("Divya Menon", "divya.menon@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 6),
            ("Harsh Vardhan", "harsh.vardhan@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 1),
            ("Kavya Bansal", "kavya.bansal@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 6),
            ("Nikhil Gokhale", "nikhil.gokhale@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 2),
            ("Shruti Agarwal", "shruti.agarwal@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 6),
            ("Omkar Sawant", "omkar.sawant@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 5),
            ("Isha Choudhary", "isha.choudhary@datastraw.demo", "Pod Gamma (Food & Nutrition)", "Agent", 6),
            # Pod Delta
            ("Raghav Sinha", "raghav.sinha@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Pod Lead", 6),
            ("Aditi Patwardhan", "aditi.patwardhan@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 6),
            ("Pranav Shetty", "pranav.shetty@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 0),
            ("Simran Kaur", "simran.kaur@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 6),
            ("Yashwant Patil", "yashwant.patil@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 3),
            ("Neha Gupta", "neha.gupta@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 6),
            ("Varun Khanna", "varun.khanna@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 4),
            ("Rhea D'Souza", "rhea.dsouza@datastraw.demo", "Pod Delta (Home & Lifestyle)", "Agent", 6),
        ]

        emp_ids = {}
        for name, email, pod_name, role, pref_off in employees_data:
            cur = conn.execute(
                """
                INSERT INTO employees (name, email, pod_id, role, preferred_weekly_off)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, email, pod_ids[pod_name], role, pref_off),
            )
            emp_ids[name] = cur.lastrowid

        # Helper to add a brand, its process rules, and its employee assignments cleanly
        def add_brand_setup(brand_name, pod_name, category, rules, assignments):
            cur = conn.execute(
                "INSERT INTO brands (name, pod_id, category) VALUES (?, ?, ?)",
                (brand_name, pod_ids[pod_name], category),
            )
            b_id = cur.lastrowid
            for proc_code, cal_type, min_wk, min_sun in rules:
                conn.execute(
                    """
                    INSERT INTO brand_process_rules
                    (brand_id, process_id, calendar_type, min_staff_weekday, min_staff_sunday)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (b_id, proc_ids[proc_code], cal_type, min_wk, min_sun),
                )
            for emp_name, proc_code in assignments:
                conn.execute(
                    """
                    INSERT INTO assignments (employee_id, brand_id, process_id)
                    VALUES (?, ?, ?)
                    """,
                    (emp_ids[emp_name], b_id, proc_ids[proc_code]),
                )

        # =====================================================================
        # 4. Create 19 Single-Resource Brands (~82.6% of all 23 brands)
        #    One dedicated employee handles ALL processes for each brand.
        # =====================================================================

        # Pod Alpha — 4 single-resource brands
        add_brand_setup(
            "GlowBotanics", "Pod Alpha (Beauty & Wellness)", "Skincare",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Priya Nair", "CS"), ("Priya Nair", "ACC")],
        )
        add_brand_setup(
            "PureAura Oils", "Pod Alpha (Beauty & Wellness)", "Haircare",
            [("CS", "DAILY_EX_HOLIDAYS", 1, 1), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Sneha Kulkarni", "CS"), ("Sneha Kulkarni", "NDR")],
        )
        add_brand_setup(
            "DermaLeaf", "Pod Alpha (Beauty & Wellness)", "Skincare",
            [("CS", "365_DAYS", 1, 1), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Ananya Iyer", "CS"), ("Ananya Iyer", "ACC")],
        )
        add_brand_setup(
            "ZenBath Co.", "Pod Alpha (Beauty & Wellness)", "Bath & Body",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("RET", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Meera Pillai", "CS"), ("Meera Pillai", "RET")],
        )

        # Pod Beta — 5 single-resource brands (Pooja manages TWO brands to test multi-brand impact!)
        add_brand_setup(
            "LoomCraft", "Pod Beta (Fashion & Apparel)", "Ethnic Wear",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Nisha Verma", "CS"), ("Nisha Verma", "NDR")],
        )
        add_brand_setup(
            "StrideLab", "Pod Beta (Fashion & Apparel)", "Footwear",
            [("CS", "DAILY_EX_HOLIDAYS", 1, 1), ("ACC", "DAILY_EX_HOLIDAYS", 1, 1)],
            [("Pooja Sharma", "CS"), ("Pooja Sharma", "ACC")],
        )
        add_brand_setup(
            "KnitTheory", "Pod Beta (Fashion & Apparel)", "Winterwear",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("RET", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Pooja Sharma", "CS"), ("Pooja Sharma", "RET")],
        )
        add_brand_setup(
            "Solstice Shades", "Pod Beta (Fashion & Apparel)", "Eyewear",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Tanya Chatterjee", "CS"), ("Tanya Chatterjee", "ACC")],
        )
        add_brand_setup(
            "Canvas & Co.", "Pod Beta (Fashion & Apparel)", "Bags",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Ritika Sen", "CS"), ("Ritika Sen", "NDR")],
        )

        # Pod Gamma — 5 single-resource brands (Kavya manages TWO brands!)
        add_brand_setup(
            "BeanForge Roasters", "Pod Gamma (Food & Nutrition)", "Coffee",
            [("CS", "365_DAYS", 1, 1), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Divya Menon", "CS"), ("Divya Menon", "ACC")],
        )
        add_brand_setup(
            "NutriPulse", "Pod Gamma (Food & Nutrition)", "Supplements",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("RET", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Kavya Bansal", "CS"), ("Kavya Bansal", "RET")],
        )
        add_brand_setup(
            "MilletBite", "Pod Gamma (Food & Nutrition)", "Healthy Snacks",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Kavya Bansal", "CS"), ("Kavya Bansal", "NDR")],
        )
        add_brand_setup(
            "SpiceRoute Pantry", "Pod Gamma (Food & Nutrition)", "Gourmet Food",
            [("CS", "DAILY_EX_HOLIDAYS", 1, 1), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Shruti Agarwal", "CS"), ("Shruti Agarwal", "NDR")],
        )
        add_brand_setup(
            "CocoaKind", "Pod Gamma (Food & Nutrition)", "Chocolates",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Isha Choudhary", "CS"), ("Isha Choudhary", "ACC")],
        )

        # Pod Delta — 5 single-resource brands
        add_brand_setup(
            "HearthStone Living", "Pod Delta (Home & Lifestyle)", "Home Decor",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Aditi Patwardhan", "CS"), ("Aditi Patwardhan", "NDR")],
        )
        add_brand_setup(
            "SleepCloud", "Pod Delta (Home & Lifestyle)", "Bedding",
            [("CS", "DAILY_EX_HOLIDAYS", 1, 1), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Simran Kaur", "CS"), ("Simran Kaur", "ACC")],
        )
        add_brand_setup(
            "BrewCraft Steel", "Pod Delta (Home & Lifestyle)", "Kitchenware",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("NDR", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Neha Gupta", "CS"), ("Neha Gupta", "NDR")],
        )
        add_brand_setup(
            "TerraPlanter", "Pod Delta (Home & Lifestyle)", "Gardening",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("RET", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Rhea D'Souza", "CS"), ("Rhea D'Souza", "RET")],
        )
        add_brand_setup(
            "LumenDesk", "Pod Delta (Home & Lifestyle)", "Workspace Gear",
            [("CS", "SUN_HOLIDAYS_OFF", 1, 0), ("ACC", "SUN_HOLIDAYS_OFF", 1, 0)],
            [("Varun Khanna", "CS"), ("Varun Khanna", "ACC")],
        )

        # =====================================================================
        # 5. Create 4 Multi-Employee Brands (~17.4% of all 23 brands)
        #    Demonstrates separate processes, shared processes, and min_staff > 1
        # =====================================================================

        # Multi-Brand 1 (Pod Alpha): 3 employees, SEPARATE processes + different calendars
        add_brand_setup(
            "VelvetSkin Flagship", "Pod Alpha (Beauty & Wellness)", "Premium Skincare",
            [
                ("CS", "365_DAYS", 1, 1),
                ("ACC", "DAILY_EX_HOLIDAYS", 1, 1),
                ("NDR", "SUN_HOLIDAYS_OFF", 1, 0),
            ],
            [
                ("Rohan Deshmukh", "CS"),
                ("Vikram Joshi", "ACC"),
                ("Kabir Malhotra", "NDR"),
            ],
        )

        # Multi-Brand 2 (Pod Beta): 3 employees, OVERLAPPING CS (needs 2 staff weekdays, 1 Sun)
        add_brand_setup(
            "UrbanThread D2C", "Pod Beta (Fashion & Apparel)", "Streetwear",
            [
                ("CS", "365_DAYS", 2, 1),
                ("ACC", "DAILY_EX_HOLIDAYS", 1, 1),
                ("NDR", "SUN_HOLIDAYS_OFF", 1, 0),
            ],
            [
                ("Arjun Reddy", "CS"),
                ("Siddharth Rao", "CS"),
                ("Karan Bhatia", "CS"),      # Cross-trained backup on CS + primary on ACC & NDR
                ("Karan Bhatia", "ACC"),
                ("Karan Bhatia", "NDR"),
            ],
        )

        # Multi-Brand 3 (Pod Gamma): 3 employees, 2 share CS (365-day staggered offs), 1 on RET/ACC
        add_brand_setup(
            "VitalFuel Nutrition", "Pod Gamma (Food & Nutrition)", "Sports Nutrition",
            [
                ("CS", "365_DAYS", 1, 1),
                ("ACC", "DAILY_EX_HOLIDAYS", 1, 1),
                ("RET", "SUN_HOLIDAYS_OFF", 1, 0),
            ],
            [
                ("Harsh Vardhan", "CS"),
                ("Nikhil Gokhale", "CS"),
                ("Omkar Sawant", "ACC"),
                ("Omkar Sawant", "RET"),
            ],
        )

        # Multi-Brand 4 (Pod Delta): 2 employees, BOTH share CS (365-day coverage) + split NDR/ACC
        add_brand_setup(
            "NestIQ SmartHome", "Pod Delta (Home & Lifestyle)", "Smart Gadgets",
            [
                ("CS", "365_DAYS", 1, 1),
                ("ACC", "SUN_HOLIDAYS_OFF", 1, 0),
                ("NDR", "SUN_HOLIDAYS_OFF", 1, 0),
            ],
            [
                ("Pranav Shetty", "CS"),
                ("Pranav Shetty", "ACC"),
                ("Yashwant Patil", "CS"),
                ("Yashwant Patil", "NDR"),
            ],
        )

        # 6. Public Holidays (Dec 2026 + 2027 Indian operational holidays)
        holidays = [
            ("2026-12-25", "Christmas Day"),
            ("2027-01-01", "New Year's Day"),
            ("2027-01-14", "Makar Sankranti"),
            ("2027-01-26", "Republic Day"),
            ("2027-03-22", "Holi"),
            ("2027-05-01", "Maharashtra Day / Labour Day"),
            ("2027-08-15", "Independence Day"),
            ("2027-10-02", "Gandhi Jayanti"),
        ]
        conn.executemany(
            "INSERT INTO public_holidays (holiday_date, name) VALUES (?, ?)", holidays
        )

        # 7. Sample Planned Leaves & Comp-Offs (Dec 2026 & Jan 2027)
        leaves = [
            # December 2026
            (emp_ids["Priya Nair"], "2026-12-10", "PLANNED_LEAVE", "APPROVED", "Family function"),
            (emp_ids["Pooja Sharma"], "2026-12-14", "PLANNED_LEAVE", "APPROVED", "Medical appointment (impacts 2 brands)"),
            (emp_ids["Arjun Reddy"], "2026-12-16", "COMP_OFF", "APPROVED", "Comp-off for working Sunday"),
            (emp_ids["Harsh Vardhan"], "2026-12-18", "PLANNED_LEAVE", "APPROVED", "Personal leave (Nikhil covers CS)"),
            (emp_ids["Rohan Deshmukh"], "2026-12-22", "COMP_OFF", "APPROVED", "Comp-off for weekend coverage"),
            # January 2027
            (emp_ids["Priya Nair"], "2027-01-08", "PLANNED_LEAVE", "APPROVED", "Personal travel"),
            (emp_ids["Pooja Sharma"], "2027-01-12", "PLANNED_LEAVE", "APPROVED", "Planned leave (impacts 2 brands)"),
            (emp_ids["Arjun Reddy"], "2027-01-19", "COMP_OFF", "APPROVED", "Comp-off for Jan 1 holiday shift"),
            (emp_ids["Harsh Vardhan"], "2027-01-21", "PLANNED_LEAVE", "APPROVED", "Out of station (Nikhil covers CS)"),
        ]
        conn.executemany(
            """
            INSERT INTO employee_leaves (employee_id, leave_date, leave_type, status, notes)
            VALUES (?, ?, ?, ?, ?)
            """,
            leaves,
        )

        conn.commit()

    return get_seed_summary()


def get_seed_summary() -> dict:
    """Return quick counts to verify the dataset matches all assessment constraints."""
    with get_connection() as conn:
        total_employees = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        total_pods = conn.execute("SELECT COUNT(*) FROM pods").fetchone()[0]
        total_brands = conn.execute("SELECT COUNT(*) FROM brands").fetchone()[0]
        total_rules = conn.execute("SELECT COUNT(*) FROM brand_process_rules").fetchone()[0]
        total_assignments = conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]

        brand_staff_counts = conn.execute(
            """
            SELECT brand_id, COUNT(DISTINCT employee_id) AS emp_count
            FROM assignments
            GROUP BY brand_id
            """
        ).fetchall()

        single_resource = sum(1 for row in brand_staff_counts if row["emp_count"] == 1)
        multi_resource = sum(1 for row in brand_staff_counts if row["emp_count"] > 1)

    return {
        "pods": total_pods,
        "employees": total_employees,
        "brands": total_brands,
        "single_resource_brands": single_resource,
        "multi_resource_brands": multi_resource,
        "single_resource_pct": round((single_resource / total_brands) * 100, 1) if total_brands else 0,
        "rules": total_rules,
        "assignments": total_assignments,
    }


if __name__ == "__main__":
    summary = seed_database()
    print("Database seeded successfully!")
    for key, value in summary.items():
        print(f"  - {key}: {value}")