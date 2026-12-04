@ignore
Feature: Create ticket authorization

  Scenario: Create an authorization header
    Given url baseUrl
    Given path 'spending-history'
    And request
      """
      {
        "files": [
          {
            "filename": "requires_one_file.pdf",
            "fileSizeBytes": 1048576
          }
        ]
      }
      """
    When method post
    Then status 200
    And match response.ticketId == '#string'
    And match response.secret == '#string'
    * def authorization = 'Ticket ' + response.ticketId + ':' + response.secret