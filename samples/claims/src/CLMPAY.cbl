       IDENTIFICATION DIVISION.
       PROGRAM-ID. CLMPAY.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       77  OWN-RISK                PIC 9(5) VALUE 250.
       LINKAGE SECTION.
           COPY CLMREC.
       77  LS-PAYOUT               PIC 9(7)V99.
       PROCEDURE DIVISION USING CLAIM-RECORD LS-PAYOUT.
       WORK-OUT-PAYOUT.
           EVALUATE TRUE
               WHEN CLM-FIRE
                   MOVE CLM-DAMAGE TO LS-PAYOUT
               WHEN CLM-THEFT
                   PERFORM THEFT-PAYOUT
               WHEN CLM-WATER
                   COMPUTE LS-PAYOUT = CLM-DAMAGE * 0.80
               WHEN OTHER
                   MOVE 0 TO LS-PAYOUT
           END-EVALUATE.
           IF CLM-DAYS-LATE > 30
               DIVIDE 2 INTO LS-PAYOUT
           END-IF.
           IF LS-PAYOUT > OWN-RISK
               SUBTRACT OWN-RISK FROM LS-PAYOUT
           ELSE
               MOVE 0 TO LS-PAYOUT
           END-IF.
           GOBACK.
       THEFT-PAYOUT.
           IF CLM-POLICE-REPORT = "Y"
               MOVE CLM-DAMAGE TO LS-PAYOUT
           ELSE
               MOVE 0 TO LS-PAYOUT
           END-IF.
           IF LS-PAYOUT > 5000
               MOVE 5000 TO LS-PAYOUT
           END-IF.
