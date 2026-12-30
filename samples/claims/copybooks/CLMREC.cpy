       01  CLAIM-RECORD.
           05  CLM-NUMBER          PIC 9(8).
           05  CLM-POLICY          PIC X(10).
           05  CLM-TYPE            PIC X.
               88  CLM-FIRE        VALUE "F".
               88  CLM-THEFT       VALUE "T".
               88  CLM-WATER       VALUE "W".
           05  CLM-DAMAGE          PIC 9(7)V99.
           05  CLM-DAYS-LATE       PIC 9(3).
           05  CLM-POLICE-REPORT   PIC X.
