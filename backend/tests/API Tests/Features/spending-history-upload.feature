Feature: Spending History batch uploads to presigned S3 URLs

  # Uploads PDFs to the presigned URLs returned by submit.
  # The PDFs contain no text, so if the upload watcher is ever deployed the
  # pipeline fails early instead of spending anything on inference.
  #
  # Cleanup runs in afterScenario, so it happens even if an upload fails.
  # It needs the AWS CLI on the PATH, logged in to the dev account.
  # The bucket name is read from the presigned URL; set UPLOADS_BUCKET_NAME
  # to override it.

  Background:
  * url 'https://5m782q7f45.execute-api.us-east-1.amazonaws.com/dev'
  * def cleanup = { prefix: null, bucket: null }
  * def bucketFromUrl =
    """
    function(u) {
      var m = u.match(/^https:\/\/([^\/]+)\.s3[.\-][^\/]*amazonaws\.com\//);
      if (m) return m[1];
      m = u.match(/^https:\/\/s3[.\-][^\/]*amazonaws\.com\/([^\/?]+)\//);
      return m ? m[1] : null;
    }
    """
  * configure afterScenario =
    """
    function() {
      if (!cleanup.prefix || !cleanup.bucket) {
        karate.log('cleanup: nothing to remove');
        return;
      }
      var target = 's3://' + cleanup.bucket + '/' + cleanup.prefix;
      karate.log('cleanup: removing', target);
      var out = karate.exec(['aws', 's3', 'rm', target, '--recursive']);
      karate.log(out);
    }
    """

  Scenario: Submit a batch and upload blank PDFs to the presigned URLs
    Given path 'spending-history'
    And request
      """
      {
        "files": [
          { "filename": "jan.pdf", "fileSizeBytes": 1048576 },
          { "filename": "feb.pdf", "fileSizeBytes": 1048576 }
        ]
      }
      """
    When method post
    Then status 200
    And match response.uploads == '#[2]'
    * def uploads = response.uploads
    * def envBucket = java.lang.System.getenv('UPLOADS_BUCKET_NAME')
    * cleanup.prefix = response.uploadPrefix
    * cleanup.bucket = envBucket ? envBucket : bucketFromUrl(uploads[0].uploadUrl)
    * print 'uploading to bucket', cleanup.bucket, 'prefix', cleanup.prefix

    # Content-Type must match the application/pdf the URL was signed with,
    # otherwise S3 returns 403 SignatureDoesNotMatch.
    Given url uploads[0].uploadUrl
    And header Content-Type = 'application/pdf'
    And request read('payloads/jan.pdf')
    When method put
    Then status 200

    Given url uploads[1].uploadUrl
    And header Content-Type = 'application/pdf'
    And request read('payloads/feb.pdf')
    When method put
    Then status 200
